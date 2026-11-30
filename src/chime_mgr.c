#include "chime.h"

#include <fcntl.h>
#include <string.h>
#include <sys/iofunc.h>
#include <sys/dispatch.h>
#include <sys/neutrino.h>
#include <unistd.h>

static FILE *device_log;
static int scene;

static int64_t complete_audio_work(void)
{
    int64_t cpu_end = now_ns(CLOCK_THREAD_CPUTIME_ID) + 2 * MS;
    while (now_ns(CLOCK_THREAD_CPUTIME_ID) < cpu_end) {
        /* Stand-in for two milliseconds of CPU work in an audio backend. */
    }
    return now_ns(CLOCK_MONOTONIC);
}

static int notification_pulse(message_context_t *ctp, int code, unsigned flags, void *handle)
{
    (void)flags;
    int media = code == _PULSE_CODE_MINAVAIL + 1;
    FILE *log = handle;
    int sequence = ctp->msg->pulse.value.sival_int;
    if (sequence < 1 || sequence > (media ? MEDIA_COUNT : ROUTINE_COUNT))
        return 0;
    struct sched_param priority;
    if (SchedGet(0, 0, &priority) == -1)
        fail("SchedGet");
    int64_t started = now_ns(CLOCK_MONOTONIC);
    int64_t served = complete_audio_work();
    if (fprintf(log, "%d,%" PRId64 ",%" PRId64 ",%d\n",
                sequence, started, served, priority.sched_curpriority) < 0 ||
        fflush(log) == EOF)
        fail(media ? MEDIA_SERVED : ROUTINE_SERVED);
    return 0;
}

static int write_tone(resmgr_context_t *ctp, io_write_t *msg, iofunc_ocb_t *ocb)
{
    int error = iofunc_write_verify(ctp, msg, ocb, NULL);
    if (error != EOK)
        return error;
    if ((msg->i.xtype & _IO_XTYPE_MASK) != _IO_XTYPE_NONE)
        return ENOSYS;

    size_t length = _IO_WRITE_GET_NBYTES(msg);
    char command[5] = {0};
    if (length != 4)
        return EINVAL;
    if (resmgr_msgread(ctp, command, length, sizeof(msg->i)) != (ssize_t)length)
        return EIO;
    if (memcmp(command, "turn", 4) && memcmp(command, "belt", 4) &&
        memcmp(command, "adas", 4))
        return EINVAL;

    struct sched_param priority;
    if (SchedGet(0, 0, &priority) == -1)
        return errno;
    int64_t started = now_ns(CLOCK_MONOTONIC);
    /* Stage an in-flight turn write so both following requests queue behind it. */
    if (scene && !strcmp(command, "turn"))
        sleep_until(started + 80 * MS);
    int64_t served = complete_audio_work();

    if (fprintf(device_log, "%d,%s,%" PRId64 ",%" PRId64 ",%d\n",
                ctp->info.pid, command, started, served, priority.sched_curpriority) < 0 ||
        fflush(device_log) == EOF)
        return EIO;

    _IO_SET_WRITE_NBYTES(ctp, length);
    ocb->attr->flags |= IOFUNC_ATTR_MTIME | IOFUNC_ATTR_CTIME;
    return _RESMGR_NPARTS(0);
}

static void attach_notification(dispatch_t *dispatch, int code, const char *path)
{
    FILE *log = open_log(path, "w");
    if (fputs("sequence,started_ns,served_ns,priority\n", log) == EOF || fflush(log) == EOF)
        fail(path);
    if (pulse_attach(dispatch, 0, code, notification_pulse, log) == -1)
        fail("pulse_attach");
}

static void attach_notifications(dispatch_t *dispatch, int channel, int media)
{
    attach_notification(dispatch, _PULSE_CODE_MINAVAIL, ROUTINE_SERVED);
    if (media)
        attach_notification(dispatch, _PULSE_CODE_MINAVAIL + 1, MEDIA_SERVED);
    FILE *endpoint = open_log(ROUTINE_CHANNEL, "w");
    if (fprintf(endpoint, "%d,%d\n", getpid(), channel) < 0 || fclose(endpoint) == EOF)
        fail(ROUTINE_CHANNEL);
}

int main(int argc, char **argv)
{
    unsigned flags = _NTO_CHF_UNBLOCK | _NTO_CHF_DISCONNECT;
    int base = MANAGER_PRIORITY, routine = 0, media = 0;
    for (int i = 1; i < argc; ++i) {
        if (!strcmp(argv[i], "--no-inherit")) {
            flags |= _NTO_CHF_FIXED_PRIORITY;
        } else if (!strcmp(argv[i], "--always-high")) {
            flags |= _NTO_CHF_FIXED_PRIORITY;
            base = BLINKER_PRIORITY;
        } else if (!strcmp(argv[i], "--measure-routine")) {
            routine = 1;
        } else if (!strcmp(argv[i], "--measure-media")) {
            media = 1;
        } else if (!strcmp(argv[i], "--scene")) {
            scene = 1;
        } else {
            fprintf(stderr, "Usage: chime_mgr [--no-inherit|--always-high] "
                            "[--measure-routine [--measure-media]|--scene]\n");
            return EXIT_FAILURE;
        }
    }
    if (media && (!routine || scene)) {
        fprintf(stderr, "--measure-media requires --measure-routine without --scene.\n");
        return EXIT_FAILURE;
    }

    int log_fd = open(DEVICE_LOG, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0640);
    if (log_fd == -1)
        fail(DEVICE_LOG);
    device_log = fdopen(log_fd, "w");
    if (!device_log)
        fail("fdopen " DEVICE_LOG);
    if (fputs("pid,command,started_ns,served_ns,priority\n", device_log) == EOF ||
        fflush(device_log) == EOF)
        fail(DEVICE_LOG);

    int channel = ChannelCreate(flags);
    if (channel == -1)
        fail("ChannelCreate");
    dispatch_t *dispatch = dispatch_create_channel(channel, DISPATCH_FLAG_NOLOCK);
    if (!dispatch)
        fail("dispatch_create_channel");
    if (routine)
        attach_notifications(dispatch, channel, media);

    iofunc_attr_t device;
    iofunc_attr_init(&device, S_IFCHR | 0660, NULL, NULL);
    resmgr_connect_funcs_t connect_funcs;
    resmgr_io_funcs_t io_funcs;
    iofunc_func_init(_RESMGR_CONNECT_NFUNCS, &connect_funcs, _RESMGR_IO_NFUNCS, &io_funcs);
    io_funcs.write = write_tone;
    resmgr_attr_t limits = { .nparts_max = 1, .msg_max_size = 2048 };
    if (resmgr_attach(dispatch, &limits, CHIME_PATH, _FTYPE_ANY, 0,
                      &connect_funcs, &io_funcs, &device) == -1)
        fail("resmgr_attach");

    dispatch_context_t *context = dispatch_context_alloc(dispatch);
    if (!context)
        fail("dispatch_context_alloc");
    for (;;) {
        /* A reply can leave the receiver boosted. Reset before the next receive. */
        set_priority(base);
        dispatch_context_t *ready = dispatch_block(context);
        if (!ready) {
            if (errno == EINTR)
                continue;
            fail("dispatch_block");
        }
        context = ready;
        if (dispatch_handler(context) == -1)
            fail("dispatch_handler");
    }
}
