# How it works

An UltraHDR file holds an ordinary SDR JPEG and a gain map: a second, small JPEG
that says how much brighter each part of the picture gets on an HDR screen. The
add-on has Blender grade both the SDR and the HDR picture, and
[libultrahdr](https://github.com/google/libultrahdr) works out the gain map
between them:

| Intent | Produced by | Passed to `ultrahdr_app` as |
|---|---|---|
| SDR base | your normal view transform (AgX / ACES / Filmic) → JPEG | `-i sdr.jpg -c 0` |
| HDR rendition | the `Rec.2100-HLG` display + an HDR view → 16-bit PNG → packed RGBA1010102 | `-p hdr.raw -a 5 -t 1 -C 2 -R 1` |

libultrahdr then only computes the gain map between them; it embeds the SDR JPEG
without recompressing it, so the base image's entropy-coded scan survives
unchanged (libultrahdr adds its own APP2 segments around it and drops Exif). The
upshot: an SDR viewer shows exactly the pixels Blender would normally export,
and the HDR rendition follows Blender's HDR view, limited to the colour gamut of
the base image (see *Gain map metadata* below). Handing libultrahdr raw
linear pixels instead — the obvious approach — makes it derive the SDR base with
its own tone mapper, which looks nothing like your viewport.

The **Auto (Linear)** mode does exactly that, for anyone who wants it. Note that
libultrahdr reads linear input as SDR-white-relative: `1.0` is 203 nits and
values clip at `10000/203 ≈ 49.26`, which is what the *SDR White* setting
rescales against.

## Why HLG and not PQ

Blender's HDR views are HLG-native — `AgX - HDR 1000 nits` resolves to the view
transform `AgX Rec.2100-HLG - HDR 1000 nits (P3 D65)` — so routing through the
PQ display only added a conversion.

It also matters for compatibility. With a PQ intent, libultrahdr tags the *gain
map* with a ~30 KB PQ monitor ICC profile, because PQ's transfer curve has to be
stored as a sampled LUT. macOS ImageIO rejects the file over it, so Finder,
Preview and Quick Look refuse to open the image at all — while more forgiving
decoders like Chrome show it fine, which makes the problem easy to miss. The
bundled encoder attaches no profile to the gain map, but an ISO 21496-1-only
`ultrahdr_app` does, and its HLG profile is a 944-byte parametric curve.
`tests/smoke_export.py` guards against a regression here, and on macOS
additionally checks the file with `sips`.

## Gain map metadata

The gain map is described twice, with the same values: as ISO 21496-1, and as
XMP (the `hdrgm:` namespace of Adobe Gain Map and Android Ultra HDR v1). Readers
that predate ISO 21496-1, such as Android 14 and earlier, understand only the XMP
form and would otherwise show SDR. (libultrahdr's own decoder is no such reader:
1.1.1 and 1.2.0 fail on any file with a current ISO 21496-1 block.)

XMP cannot express everything ISO 21496-1 can, so carrying both has a small cost:
the gain map is computed in the base image's gamut rather than in Rec.2100, and
its three channels share one value range. HDR colours outside the base gamut are
clipped to it; set the scene's display to `Display P3` for a wider base.

The shared range is limited to between half and eight times the SDR value. The
gain map has 256 steps for the whole range, and without a limit a few extreme
pixels could stretch it over 20 stops, which made highlights and saturated
colours less accurate. *Auto (Linear)* is not limited, because its highlights can
be up to 49 times SDR white.

This is compiled into the bundled binary (`-DUHDR_WRITE_XMP=ON`, off by default
upstream). An `ultrahdr_app` of your own, set in the add-on preferences, writes
whatever it was built for.

## The colour profile of the base image

Blender 5.3.0 labels the ICC profile in its JPEGs "part 0 of 1", where numbering
starts at 1. libultrahdr copies it unchanged and macOS then refuses the whole
file, so the add-on corrects the numbering before encoding.

## Why a separate program

`ultrahdr_app` runs as a separate process rather than through ctypes on purpose:
a fault inside libultrahdr then cannot take Blender, and an unsaved render, down
with it.
