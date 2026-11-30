#include "chime.h"

#include <string.h>

int main(int argc, char **argv)
{
    if (argc != 3 || (strcmp(argv[2], "on") && strcmp(argv[2], "off") &&
                     strcmp(argv[2], "high"))) {
        fprintf(stderr, "Usage: chime_watch START_NS on|off|high\n");
        return EXIT_FAILURE;
    }
    int64_t epoch = parse_epoch(argv[1]);
    set_priority(WATCH_PRIORITY);
    sleep_until(epoch + SECOND);
    FILE *beats = open_log(BEAT_LOG, "r");
    FILE *ai = open_log(AI_LOG, "r");
    char line[192];
    if (!fgets(line, sizeof(line), beats) || !fgets(line, sizeof(line), ai))
        fail("read telemetry header");

    unsigned total = 0, late = 0;
    uint64_t tokens = 0;
    double worst = 0.0;
    printf("CHIME WATCH | QNX | %s | turn deadline 20 ms\n", !strcmp(argv[2], "high")
           ? "fixed HIGH" : !strcmp(argv[2], "on")
           ? "priority inheritance ON" : "priority inheritance OFF");
    for (int second = 1; second <= TRIAL_SECONDS; ++second) {
        sleep_until(epoch + second * SECOND);
        unsigned before = total;
        clearerr(beats);
        while (fgets(line, sizeof(line), beats)) {
            int64_t target, sent, served;
            unsigned beat;
            if (sscanf(line, "%u,%" SCNd64 ",%" SCNd64 ",%" SCNd64,
                       &beat, &target, &sent, &served) != 4 || beat != total + 1) {
                fprintf(stderr, "Invalid turn timing row.\n");
                return EXIT_FAILURE;
            }
            total = beat;
            int64_t delay = served - target;
            if (delay > DEADLINE)
                ++late;
            if ((double)delay / MS > worst)
                worst = (double)delay / MS;
        }
        if (ferror(beats))
            fail(BEAT_LOG);

        uint64_t sampled_tokens, forwards;
        int64_t window, finished, cpu;
        clearerr(ai);
        while (fgets(line, sizeof(line), ai)) {
            if (sscanf(line, "%" SCNd64 ",%" SCNd64 ",%" SCNd64 ",%" SCNu64 ",%" SCNu64,
                       &window, &finished, &cpu, &sampled_tokens, &forwards) != 5) {
                fprintf(stderr, "Invalid inference timing row.\n");
                return EXIT_FAILURE;
            }
            tokens = sampled_tokens;
        }
        if (ferror(ai))
            fail(AI_LOG);

        double elapsed = (double)(now_ns(CLOCK_MONOTONIC) - epoch) / SECOND;
        printf("%05.2fs | TURN +%u / %2u | >20 ms %2u | max %7.3f ms | AI %5.1f tok/s\n",
               elapsed, total - before, total, late, worst, tokens / elapsed);
        if (fflush(stdout) == EOF)
            fail("watch output");
    }
    fclose(beats);
    fclose(ai);
    return EXIT_SUCCESS;
}
