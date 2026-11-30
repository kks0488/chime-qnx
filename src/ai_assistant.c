#include "chime.h"

/* Use the upstream inference functions with our own timed generation loop. */
#define TESTING
#include "../third_party/llama2.c/run.c"
#include <string.h>

enum { STORY_LENGTH = 64 };
static char story_prompt[] = "Once upon a time, on a long drive";

int main(int argc, char **argv)
{
    int matrix = argc == 5 && !strncmp(argv[4], "--load=", 7);
    int trial = matrix || (argc == 5 && !strcmp(argv[4], "--trial"));
    int64_t budget = AI_BUDGET;
    if (argc != 4 && !trial) {
        fprintf(stderr, "Usage: ai_assistant START_NS CHECKPOINT TOKENIZER [--trial|--load=light|current|heavy]\n");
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
    }
    int64_t epoch = parse_epoch(argv[1]);
    Transformer model;
    Tokenizer vocabulary;
    Sampler sampler;
    build_transformer(&model, argv[2]);
    build_tokenizer(&vocabulary, argv[3], model.config.vocab_size);
    build_sampler(&sampler, model.config.vocab_size, 1.0f, 0.9f, 42);

    int prompt[sizeof(story_prompt) + 2];
    int prompt_count;
    encode(&vocabulary, story_prompt, 1, 0, prompt, &prompt_count);
    if (model.config.seq_len < STORY_LENGTH || prompt_count < 2 ||
        prompt_count >= STORY_LENGTH) {
        fprintf(stderr, "The model must fit the demo story prompt and context.\n");
        return EXIT_FAILURE;
    }
    /* Warm the model mapping before the timed interval in each mode. */
    forward(&model, prompt[0], 0);

    FILE *metrics = open_log(AI_LOG, "w");
    if (fputs("window,finished_ns,cpu_ns,tokens,forwards\n", metrics) == EOF ||
        fflush(metrics) == EOF)
        fail(AI_LOG);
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
