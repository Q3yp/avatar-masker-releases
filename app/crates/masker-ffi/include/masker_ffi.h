#ifndef MASKER_FFI_H
#define MASKER_FFI_H

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct MaskerHandle MaskerHandle;

/// Load an ONNX model from `model_path`. Returns NULL on error (details in `*err_out`).
MaskerHandle *masker_engine_create(const char *model_path, char **err_out);

/// Free a previously created engine handle.
void masker_engine_free(MaskerHandle *handle);

/// Detect avatars & usernames in `img_path`. Returns a heap-allocated UTF-8 JSON string
/// that must be freed with `masker_string_free`.
char *masker_detect_file(const MaskerHandle *handle, const char *img_path, bool slice_2d);

/// Render redactions from `orig_path` into `out_path` using `boxes_json`, `style_json`,
/// and `conf_threshold`. Returns a heap-allocated UTF-8 JSON status string that must be
/// freed with `masker_string_free`.
char *masker_render_file(
    const char *orig_path,
    const char *out_path,
    const char *boxes_json,
    const char *style_json,
    float conf_threshold
);

/// Free any string returned by `masker_*` functions (including `err_out`).
void masker_string_free(char *ptr);

#ifdef __cplusplus
}
#endif

#endif // MASKER_FFI_H
