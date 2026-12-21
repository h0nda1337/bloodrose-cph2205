"""Render the single digest-provider change against the physically tested filter."""
from pathlib import Path

HERE = Path(__file__).resolve().parent


def render(palette, cover):
    begin = palette.index("  sha::hash256 hash;")
    end = palette.index("  if (std::find(kBootAnimationRgbDigests", begin)
    row = palette[palette.index("  std::array<uint8_t, movieWidth * 3>", begin):
                  palette.index("    sha::hash_update", begin)]
    row = "\n".join("  " + line for line in row.rstrip().splitlines())
    old = palette[palette.index("  char hex[65];", begin):end]
    old = old.replace("  FrameDigest digest{};\n", "")
    old = "\n".join("  " + line for line in old.rstrip().splitlines())
    body = f"""  // Hash exactly the approved normalized RGB byte stream on either path.
  const auto rows = [&](const auto& consume) {{
{row}
      if (!consume(packedRgb)) return false;
    }}
    return true;
  }};
  FrameDigest digest{{}};
  if (!TrySystemMovieSha256(rows, digest)) {{
    sha::hash256 hash;
    sha::hash_init(&hash);
    rows([&](const auto& rgb) {{
      sha::hash_update(&hash, rgb.data(), rgb.size());
      return true;
    }});
{old}
  }}
"""
    palette = palette[:begin] + body + palette[end:]
    return palette.replace('#include "BootMovieCover.h"', '#include "BootMovieCover.h"\n#include "MovieSystemSha256.h"'), cover
