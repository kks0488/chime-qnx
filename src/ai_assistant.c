#include "chime.h"

/* Use the upstream inference functions with our own timed generation loop. */
#define TESTING
#include "../third_party/llama2.c/run.c"
#include <string.h>

enum { STORY_LENGTH = 64 };
static char story_prompt[] = "Once upon a time, on a long drive";
static char long_story_prompt[] =
    "Once upon a time, on a long drive through the rain, a careful driver "
    "listened to the quiet hum of the cabin while the road curved past "
    "tall pine trees, wet stone bridges, and sleepy mountain towns. Near "
    "the highway exit, a child in the back seat asked the cabin assistant "
    "for a story about a friendly little red car that always signaled "
    "every turn on time. As the clouds parted ahead, the little red car saw";

int main(int argc, char **argv)
{
    int matrix = argc == 5 && !strncmp(argv[4], "--load=", 7);
    int ttft = argc == 5 && !strncmp(argv[4], "--prompt=", 9);
    int trial = matrix || (argc == 5 && !strcmp(argv[4], "--trial"));
    int64_t budget = AI_BUDGET;
    char *selected_prompt = story_prompt;
    if (argc != 4 && !trial && !ttft) {
        fprintf(stderr, "Usage: ai_assistant START_NS CHECKPOINT TOKENIZER "
                        "[--trial|--load=light|current|heavy|--prompt=short|long]\n");
        return EXIT_FAILURE;
    }
    if (matrix) {
        const char *load = argv[4] + 7;
        if (!strcmp(load, "light"))
            budget = 100 * MS;
        else if (!strcmp(load, "heavy"))
            budget = 378 * MS;
        else if (strcmp(load, "current")) {
            fprintf(stderr, "Unknown inference load: %s\n", load);
            return EXIT_FAILURE;
        }
    } else if (ttft) {
        const char *kind = argv[4] + 9;
        if (!strcmp(kind, "long"))
            selected_prompt = long_story_prompt;
        else if (strcmp(kind, "short")) {
            fprintf(stderr, "Unknown prompt length: %s\n", kind);
            return EXIT_FAILURE;
        }
    }
    int64_t epoch = parse_epoch(argv[1]);
    Transformer model;
    Tokenizer vocabulary;
    Sampler sampler;
    build_transformer(&model, argv[2]);
    build_tokenizer(&vocabulary, argv[3], model.config.vocab_size);
    build_sampler(&sampler, model.config.vocab_size, 1.0f, 0.9f, 42);

    int prompt[sizeof(long_story_prompt) + 3];
    int prompt_count;
    encode(&vocabulary, selected_prompt, 1, 0, prompt, &prompt_count);
    int max_seq = ttft ? prompt_count + TTFT_REPLY_TOKENS : STORY_LENGTH;
    if (model.config.seq_len < max_seq || prompt_count < 2 ||
        (!ttft && prompt_count >= STORY_LENGTH)) {
        fprintf(stderr, "The model must fit the demo story prompt and context.\n");
        return EXIT_FAILURE;
    }
    /* Warm the model mapping before the timed interval in each mode. */
    forward(&model, prompt[0], 0);

    FILE *metrics = open_log(AI_LOG, "w");
    if (fputs("window,finished_ns,cpu_ns,tokens,forwards\n", metrics) == EOF ||
        fflush(metrics) == EOF)
        fail(AI_LOG);
    if (ttft) {
        FILE *ttft_metrics = open_log(TTFT_LOG, "w");
        if (fputs("request,prompt_tokens,reply_tokens,scheduled_ns,started_ns,"
                  "first_token_ns,finished_ns,prefill_cpu_ns,total_cpu_ns,"
                  "ttft_ms,total_ms\n", ttft_metrics) == EOF ||
            fflush(ttft_metrics) == EOF)
            fail(TTFT_LOG);
        set_priority(AI_PRIORITY);
        if (now_ns(CLOCK_MONOTONIC) >= epoch + TTFT_LEAD) {
            fprintf(stderr, "Model startup missed the first request schedule.\n");
            return EXIT_FAILURE;
        }
        uint64_t tokens = 0, forwards = 0;
        for (int req = 1; req <= TTFT_REQUESTS; ++req) {
            int64_t scheduled = epoch + TTFT_LEAD + (int64_t)(req - 1) * TTFT_PERIOD;
            sleep_until(scheduled);
            int64_t started = now_ns(CLOCK_MONOTONIC);
            int64_t start_cpu = now_ns(CLOCK_THREAD_CPUTIME_ID);
            int64_t first_token_ns = 0, prefill_cpu = 0;
            int token = prompt[0], reply_tokens = 0;
            fputs(selected_prompt, stdout);
            for (int pos = 0; pos < prompt_count + TTFT_REPLY_TOKENS - 1; ++pos) {
                float *logits = forward(&model, token, pos);
                ++forwards;
                int next = pos < prompt_count - 1
                    ? prompt[pos + 1] : sample(&sampler, logits);
                if (pos == prompt_count - 1) {
                    prefill_cpu = now_ns(CLOCK_THREAD_CPUTIME_ID) - start_cpu;
                    first_token_ns = now_ns(CLOCK_MONOTONIC);
                }
                if (pos >= prompt_count - 1) {
                    if (next == 1 || next == 2)
                        break;
                    ++tokens;
                    ++reply_tokens;
                    safe_printf(decode(&vocabulary, token, next));
                }
                token = next;
            }
            putchar('\n');
            int64_t total_cpu = now_ns(CLOCK_THREAD_CPUTIME_ID) - start_cpu;
            int64_t finished = now_ns(CLOCK_MONOTONIC);
            if (fflush(stdout) == EOF ||
                fprintf(metrics, "%d,%" PRId64 ",%" PRId64 ",%" PRIu64 ",%" PRIu64 "\n",
                        req, finished, total_cpu, tokens, forwards) < 0 ||
                fflush(metrics) == EOF ||
                fprintf(ttft_metrics,
                        "%d,%d,%d,%" PRId64 ",%" PRId64 ",%" PRId64 ",%" PRId64 ","
                        "%" PRId64 ",%" PRId64 ",%.6f,%.6f\n",
                        req, prompt_count, reply_tokens, scheduled, started,
                        first_token_ns, finished, prefill_cpu, total_cpu,
                        (double)(first_token_ns - scheduled) / MS,
                        (double)(finished - scheduled) / MS) < 0 ||
                fflush(ttft_metrics) == EOF)
                fail("ttft output");
        }
        if (fclose(ttft_metrics) == EOF || fclose(metrics) == EOF || fflush(stdout) == EOF)
            fail("ttft output");
        free_sampler(&sampler);
        free_tokenizer(&vocabulary);
        free_transformer(&model);
        return EXIT_SUCCESS;
    }
    set_priority(AI_PRIORITY);
    int64_t first = epoch - AI_LEAD;
    if (now_ns(CLOCK_MONOTONIC) >= first) {
        fprintf(stderr, "Model startup missed the first inference window.\n");
        return EXIT_FAILURE;
    }

    int position = 0, token = prompt[0];
    uint64_t tokens = 0, forwards = 0;
    for (int64_t window = 1; !trial || window <= AI_WINDOWS; ++window) {
        int64_t release = first + (window - 1) * AI_PERIOD;
        sleep_until(release);
        int64_t start_cpu = now_ns(CLOCK_THREAD_CPUTIME_ID);
        int64_t used;
        do {
            if (position == 0)
                fputs(story_prompt, stdout);
            float *logits = forward(&model, token, position);
            ++forwards;
            int next = position < prompt_count - 1
                ? prompt[position + 1] : sample(&sampler, logits);
            if (position >= prompt_count - 1 && next != 1) {
                ++tokens;
                safe_printf(decode(&vocabulary, token, next));
            }
            if (++position == STORY_LENGTH || next == 1) {
                putchar('\n');
                position = 0;
                token = prompt[0];
            } else {
                token = next;
            }
            used = now_ns(CLOCK_THREAD_CPUTIME_ID) - start_cpu;
        } while (used < budget && (!matrix || now_ns(CLOCK_MONOTONIC) < release + AI_PERIOD));
        if (fflush(stdout) == EOF ||
            fprintf(metrics, "%" PRId64 ",%" PRId64 ",%" PRId64 ",%" PRIu64 ",%" PRIu64 "\n",
                    window, now_ns(CLOCK_MONOTONIC), used, tokens, forwards) < 0 ||
            fflush(metrics) == EOF)
            fail("inference output");
    }
    putchar('\n');
    if (fclose(metrics) == EOF || fflush(stdout) == EOF)
        fail("inference output");
    free_sampler(&sampler);
    free_tokenizer(&vocabulary);
    free_transformer(&model);
    return EXIT_SUCCESS;
}
