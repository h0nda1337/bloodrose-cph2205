/* Host verification only. Sample tightly packed RGB from independently
 * calculated coordinate tables, keeping the horizontal pass unrounded. */
#include <stdint.h>
#include <stdlib.h>

int panel_cover_rgb(const uint8_t *input, uint8_t *output,
                    const uint16_t *left, const uint8_t *x_weight,
                    const uint16_t *top, const uint8_t *y_weight) {
    enum { source_width = 720, source_height = 1612, width = 1080, height = 2400,
           row_channels = width * 3 };
    uint16_t *intermediate = malloc((size_t)source_height * row_channels * sizeof(*intermediate));
    if (!intermediate) return 0;

    for (int y = 0; y < source_height; y++) {
        const uint8_t *row = input + y * source_width * 3;
        uint16_t *scaled = intermediate + y * row_channels;
        for (int x = 0; x < width; x++) {
            int first = left[x];
            int second = first + (first + 1 < source_width);
            int weight = x_weight[x];
            for (int c = 0; c < 3; c++)
                scaled[x * 3 + c] = (6 - weight) * row[first * 3 + c] + weight * row[second * 3 + c];
        }
    }
    for (int y = 0; y < height; y++) {
        int first = top[y];
        int second = first + (first + 1 < source_height);
        const uint16_t *a = intermediate + first * row_channels;
        const uint16_t *b = intermediate + second * row_channels;
        int weight = y_weight[y];
        uint8_t *row = output + y * row_channels;
        for (int c = 0; c < row_channels; c++)
            row[c] = ((6 - weight) * a[c] + weight * b[c] + 18) / 36;
    }
    free(intermediate);
    return 1;
}
