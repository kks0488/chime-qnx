#ifndef CHIME_H
#define CHIME_H

#include <errno.h>
#include <inttypes.h>
#include <pthread.h>
#include <sched.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

#define MS INT64_C(1000000)
#define SECOND INT64_C(1000000000)
#define CHIME_PATH "/dev/chime"
#define DEVICE_LOG "/tmp/chime.csv"
#define BEAT_LOG "beats.csv"
#define AI_LOG "ai.csv"
#define ROUTINE_CHANNEL "routine.channel"
#define ROUTINE_SENT "routine_sent.csv"
#define ROUTINE_SERVED "routine_served.csv"
#define MEDIA_SENT "media_sent.csv"
#define MEDIA_SERVED "media_served.csv"
#define TTFT_LOG "ttft.csv"
#define ROUTINE_LEAD (17 * MS)
#define ROUTINE_PERIOD (40 * MS)
#define MEDIA_PERIOD (5 * MS)
#define TTFT_LEAD (50 * MS)
#define TTFT_PERIOD (2400 * MS)

enum {
    WATCH_PRIORITY = 8, MANAGER_PRIORITY = 10, AI_PRIORITY = 20,
    BLINKER_PRIORITY = 30, BEATS = 91, AI_WINDOWS = 77, TRIAL_SECONDS = 30,
    ROUTINE_PRIORITY = 15, RELEASE_PRIORITY = 31, ROUTINE_COUNT = 725,
    MEDIA_PRIORITY = 10, MEDIA_COUNT = (TRIAL_SECONDS * SECOND) / MEDIA_PERIOD,
    BELT_PRIORITY = 32, ADAS_PRIORITY = 35,
    TTFT_REQUESTS = 12, TTFT_REPLY_TOKENS = 24,
};
#define BEAT_PERIOD (333 * MS)
#define AI_PERIOD (389 * MS)
#define AI_LEAD (20 * MS)
#define AI_BUDGET (280 * MS)
#define DEADLINE (20 * MS)

static inline void fail(const char *what)
{
    perror(what);
    exit(EXIT_FAILURE);
}

static inline FILE *open_log(const char *path, const char *mode)
{
    FILE *file = fopen(path, mode);
    if (!file)
        fail(path);
    return file;
}

static inline int64_t now_ns(clockid_t clock)
{
    struct timespec now;
    if (clock_gettime(clock, &now) == -1)
        fail("clock_gettime");
    return (int64_t)now.tv_sec * SECOND + now.tv_nsec;
}

static inline void sleep_until(int64_t ns)
{
    struct timespec deadline = { .tv_sec = ns / SECOND, .tv_nsec = ns % SECOND };
    int error;
    do {
        error = clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &deadline, NULL);
    } while (error == EINTR);
    if (error) {
        errno = error;
        fail("clock_nanosleep");
    }
}

static inline void set_priority(int priority)
{
    struct sched_param parameters = { .sched_priority = priority };
    int error = pthread_setschedparam(pthread_self(), SCHED_FIFO, &parameters);
    if (error) {
        errno = error;
        fail("pthread_setschedparam");
    }
}

static inline int64_t parse_epoch(const char *value)
{
    char *end;
    errno = 0;
    int64_t epoch = strtoimax(value, &end, 10);
    if (errno || end == value || *end || epoch < SECOND ||
        epoch > INT64_MAX - 60 * SECOND) {
        fprintf(stderr, "Expected an absolute monotonic epoch in nanoseconds.\n");
        exit(EXIT_FAILURE);
    }
    return epoch;
}

#endif
