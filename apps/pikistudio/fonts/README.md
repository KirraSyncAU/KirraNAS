# Engine font

`Inter-Bold.ttf.b64` is Inter Bold (TTF) encoded as base64 text, so the
repository stays plain UTF-8 (the same approach as `vendor/fonts.css`).
`pikirender.py` decodes it once to a cache file for FFmpeg drawtext and
captions, and reports the font it used in health/preflight. If this
file is removed, the engine falls back to a system font (DejaVu Sans,
Liberation Sans or Noto Sans) and says so in preflight warnings.

Inter is licensed under the SIL Open Font License 1.1 — see
`../LICENSES/inter-OFL.txt`. Copyright (c) 2016 The Inter Project
Authors (https://github.com/rsms/inter).
