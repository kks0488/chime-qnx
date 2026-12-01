#include "chime.h"

#include <fcntl.h>
#include <string.h>
#include <sys/neutrino.h>
#include <unistd.h>

static int send_tone(const char *tone)
{
    int fd = open(CHIME_PATH, O_WRONLY);
    if (fd == -1)
        fail("open " CHIME_PATH);
    ssize_t written = write(fd, tone, strlen(tone));
    int error = errno;
    if (close(fd) == -1)
        fail("close " CHIME_PATH);
    if (written == -1)
        return error;
    return (size_t)written == strlen(tone) ? EOK : EIO;
}

static int64_t served_time(FILE *device_log, int64_t sent, int64_t replied)
{
    char line[128];
    clearerr(device_log); /* The manager may have appended after a previous read. */
    int pid;
    int64_t started, served;
    while (fgets(line, sizeof(line), device_log)) {
        if (sscanf(line, "%d,turn,%" SCNd64 ",%" SCNd64, &pid, &started, &served) == 3 &&
            pid == (int)getpid() && sent <= started && started <= served && served <= replied)
            return served;
    }
    if (ferror(device_log))
        fail(DEVICE_LOG);
    fprintf(stderr, "Missing matching turn event in %s\n", DEVICE_LOG);
    exit(EXIT_FAILURE);
}

static void release_notifications(int64_t epoch, int media)
{
    int pid, channel;
    FILE *endpoint = open_log(ROUTINE_CHANNEL, "r");
    if (fscanf(endpoint, "%d,%d", &pid, &channel) != 2) {
        fprintf(stderr, "Invalid routine channel.\n");
        exit(EXIT_FAILURE);
    }
    fclose(endpoint);
    int coid = ConnectAttach(0, pid, channel, _NTO_SIDE_CHANNEL, 0);
    if (coid == -1)
        fail("ConnectAttach");
    const char *path = media ? MEDIA_SENT : ROUTINE_SENT;
    int count = media ? MEDIA_COUNT : ROUTINE_COUNT;
    int priority = media ? MEDIA_PRIORITY : ROUTINE_PRIORITY;
    int code = _PULSE_CODE_MINAVAIL + media;
    int64_t first = epoch + (media ? 0 : ROUTINE_LEAD);
    int64_t period = media ? MEDIA_PERIOD : ROUTINE_PERIOD;
    FILE *sent_log = open_log(path, "w");
    if (fputs("sequence,target_ns,sent_ns,enqueued_ns\n", sent_log) == EOF)
        fail(path);
    /* Keep arrival timing independent of the work priority carried by each pulse. */
    set_priority(RELEASE_PRIORITY);
    for (int i = 1; i <= count; ++i) {
        int64_t target = first + (i - 1) * period;
        sleep_until(target);
        int64_t sent = now_ns(CLOCK_MONOTONIC);
        if (MsgSendPulse(coid, priority, code, i) == -1)
            fail("MsgSendPulse");
        if (fprintf(sent_log, "%d,%" PRId64 ",%" PRId64 ",%" PRId64 "\n",
                    i, target, sent, now_ns(CLOCK_MONOTONIC)) < 0)
            fail(path);
    }
    if (ConnectDetach(coid) == -1 || fclose(sent_log) == EOF)
        fail(path);
}

static void scene_request(int64_t epoch, const char *tone)
{
    int priority;
    int64_t offset;
    if (!strcmp(tone, "turn")) {
        priority = BLINKER_PRIORITY;
        offset = 0;
    } else if (!strcmp(tone, "belt")) {
        priority = BELT_PRIORITY;
        offset = 10 * MS;
    } else if (!strcmp(tone, "adas")) {
        priority = ADAS_PRIORITY;
        offset = 20 * MS;
    } else {
        fprintf(stderr, "Expected a scene command of turn, belt or adas.\n");
        exit(EXIT_FAILURE);
    }
    int fd = open(CHIME_PATH, O_WRONLY);
    if (fd == -1)
        fail("open " CHIME_PATH);
    set_priority(priority);
    sleep_until(epoch + offset);
    int64_t sent = now_ns(CLOCK_MONOTONIC);
    if (write(fd, tone, 4) != 4)
        fail("write " CHIME_PATH);
    int64_t replied = now_ns(CLOCK_MONOTONIC);
    if (close(fd) == -1)
        fail("close " CHIME_PATH);
    printf("%d,%s,%" PRId64 ",%" PRId64 ",%d\n", getpid(), tone, sent, replied, priority);
}

int main(int argc, char **argv)
{
    if (argc == 2 && !strcmp(argv[1], "--epoch")) {
        printf("%" PRId64 "\n", now_ns(CLOCK_MONOTONIC) + 4 * SECOND);
        return EXIT_SUCCESS;
    }
    if (argc == 3 && !strcmp(argv[1], "--tone")) {
        errno = send_tone(argv[2]);
        if (errno)
            fail("write " CHIME_PATH);
        return EXIT_SUCCESS;
    }
    if (argc == 3 && (!strcmp(argv[1], "--routine") || !strcmp(argv[1], "--media"))) {
        release_notifications(parse_epoch(argv[2]), !strcmp(argv[1], "--media"));
        return EXIT_SUCCESS;
    }
    if (argc == 4 && !strcmp(argv[1], "--scene")) {
        scene_request(parse_epoch(argv[2]), argv[3]);
        return EXIT_SUCCESS;
    }
    long expected_cpus = 1;
    if (argc == 3 && !strncmp(argv[2], "--cpus=", 7)) {
        char *end;
        errno = 0;
        expected_cpus = strtol(argv[2] + 7, &end, 10);
        if (errno || end == argv[2] + 7 || *end || expected_cpus < 1 || expected_cpus > 64) {
            fprintf(stderr, "Expected --cpus=N with 1 <= N <= 64.\n");
            return EXIT_FAILURE;
        }
    } else if (argc != 2) {
        fprintf(stderr, "Usage: blinker START_NS [--cpus=N] | --epoch | --tone COMMAND | "
                        "--routine START_NS | --media START_NS | --scene START_NS COMMAND\n");
        return EXIT_FAILURE;
    }
    if (sysconf(_SC_NPROCESSORS_ONLN) != expected_cpus) {
        fprintf(stderr, "Expected %ld online QNX vCPU(s), got %ld.\n",
                expected_cpus, sysconf(_SC_NPROCESSORS_ONLN));
        return EXIT_FAILURE;
    }

    int64_t epoch = parse_epoch(argv[1]);
    FILE *device_log = open_log(DEVICE_LOG, "r");
    FILE *beats = open_log(BEAT_LOG, "w");
    if (fputs("beat,target_ns,sent_ns,served_ns,replied_ns,late_ms\n", beats) == EOF ||
        fflush(beats) == EOF)
        fail(BEAT_LOG);
    set_priority(BLINKER_PRIORITY);

    for (int i = 0; i < BEATS; ++i) {
        int64_t target = epoch + i * BEAT_PERIOD;
        sleep_until(target);
        int64_t sent = now_ns(CLOCK_MONOTONIC);
        int fd = open(CHIME_PATH, O_WRONLY);
        if (fd == -1)
            fail("open " CHIME_PATH);
        if (write(fd, "turn", 4) != 4)
            fail("write " CHIME_PATH);
        int64_t replied = now_ns(CLOCK_MONOTONIC);
        if (close(fd) == -1)
            fail("close " CHIME_PATH);

        int64_t served = served_time(device_log, sent, replied);
        if (fprintf(beats, "%d,%" PRId64 ",%" PRId64 ",%" PRId64 ",%" PRId64 ",%.6f\n",
                    i + 1, target, sent, served, replied, (double)(served - target) / MS) < 0 ||
            fflush(beats) == EOF)
            fail(BEAT_LOG);
    }
    if (fclose(beats) == EOF)
        fail(BEAT_LOG);
    fclose(device_log);
    return EXIT_SUCCESS;
}
