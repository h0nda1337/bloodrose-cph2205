/* SPDX-License-Identifier: Apache-2.0 */
#pragma once

#include <dlfcn.h>
#include <algorithm>
#include <cstddef>

namespace bloodrose::palette {

// EVP's digest, engine and context are opaque. Use the provider already
// present in the graphics namespace when it exposes the streaming SHA-256 API.
struct evp_md_ctx_st;
struct evp_md_st;
struct engine_st;

struct MovieDigestProvider {
  evp_md_ctx_st* (*create)();
  void (*release)(evp_md_ctx_st*);
  const evp_md_st* (*sha256)();
  int (*begin)(evp_md_ctx_st*, const evp_md_st*, engine_st*);
  int (*update)(evp_md_ctx_st*, const void*, size_t);
  int (*finish)(evp_md_ctx_st*, unsigned char*, unsigned*);
};

inline const MovieDigestProvider& SystemMovieDigestProvider() {
  static const auto provider = []() {
    MovieDigestProvider api{};
    auto* library = dlopen("libcrypto.so", RTLD_NOW | RTLD_LOCAL);
    if (!library) return api;
    api.create = reinterpret_cast<decltype(api.create)>(dlsym(library, "EVP_MD_CTX_new"));
    api.release = reinterpret_cast<decltype(api.release)>(dlsym(library, "EVP_MD_CTX_free"));
    api.sha256 = reinterpret_cast<decltype(api.sha256)>(dlsym(library, "EVP_sha256"));
    api.begin = reinterpret_cast<decltype(api.begin)>(dlsym(library, "EVP_DigestInit_ex"));
    api.update = reinterpret_cast<decltype(api.update)>(dlsym(library, "EVP_DigestUpdate"));
    api.finish = reinterpret_cast<decltype(api.finish)>(dlsym(library, "EVP_DigestFinal_ex"));
    if (api.create && api.release && api.sha256 && api.begin && api.update && api.finish)
      return api;  // Keep the provider loaded while these pointers are in use.
    dlclose(library);
    return MovieDigestProvider{};
  }();
  return provider;
}

template<class Rows, class Digest>
inline bool TrySystemMovieSha256(const Rows& rows, Digest& digest) {
  const auto& api = SystemMovieDigestProvider();
  if (!api.create) return false;
  auto* context = api.create();
  if (!context) return false;
  const auto* algorithm = api.sha256();
  unsigned length = 0;
  unsigned char out[64]{};  // EVP_MAX_MD_SIZE for both OpenSSL and BoringSSL.
  const bool ok = algorithm && api.begin(context, algorithm, nullptr) == 1 &&
      rows([&](const auto& rgb) { return api.update(context, rgb.data(), rgb.size()) == 1; }) &&
      api.finish(context, out, &length) == 1 && length == digest.size();
  api.release(context);
  if (ok) std::copy_n(out, digest.size(), digest.begin());
  return ok;
}
}  // namespace bloodrose::palette
