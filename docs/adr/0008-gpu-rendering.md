# ADR 0008 — Render on the GPU through a Canvas, with a software fallback

**Status:** accepted

**Context.** Software rendering into a `pygame.Surface` snaps everything to whole pixels and
cannot sync to the display. Slow parallax layers hop a pixel every few frames, and on a
120 Hz display frames sit on screen for 2 or 3 refreshes unevenly. On Retina and other
high-DPI screens the 1x image is also upscaled by the OS, which doubles every hop and
softens every edge.

**Decision.**
- Painters draw through a small **`Canvas`** interface (`game/render/canvas.py`): shapes,
  lines, text, images, rounded rects, shadows, gradients, clipping and alpha layers.
  Coordinates are floats in logical pixels (y-down).
- **`GLCanvas`** (`game/render/gl/`) implements it with **moderngl** on an OpenGL 3.3 core
  context:
  - shapes become triangles: lines and circles directly, other polygons through
    **mapbox-earcut**;
  - small images and text are packed into one texture atlas, so a frame needs only a few
    draw calls;
  - everything is drawn into a 4x multisampled framebuffer at the full drawable
    resolution (2x on Retina), then resolved to the screen.
- The window is opened with high-DPI support and vsync. The SDL swap interval is set
  through pygame's own bundled SDL library, since pygame-ce exposes no call for it on
  `pygame.Window`. The game runs at 60 fps on every screen (enough, even on 120 Hz
  ones): a 60 fps timer holds each frame and the vsynced swap lands it on a refresh, so
  every frame takes exactly two 120 Hz physics steps (ADR 0004). Measured on a 120 Hz
  MacBook: 862 of 870 frames even, against 16 to 22 ms uneven frames before.
- **`SurfaceCanvas`** keeps the original pygame drawing code. It is used by the tests and
  CI (no GPU there), with `--software`, and automatically when an OpenGL 3.3 context
  cannot be created (old drivers, remote desktops, virtual machines).
- It must run on Windows, macOS and Linux. All three new dependencies ship binary wheels for
  each. Nothing depends on a platform beyond finding the bundled SDL library, and if that
  lookup fails the game still runs, with frame pacing from a timer instead of vsync.

**Why moderngl over pygame's `_sdl2` renderer.** The SDL renderer is experimental in
pygame-ce, has no antialiased polygons and no custom shaders. moderngl is mature, small, and
gives multisampling, float positions and shaders for gradients, glows and blur.

**Consequences.**
- Only `game/` and `app.py` import moderngl, mapbox-earcut or numpy (ADR 0002).
- The GL path is tested locally with a standalone context; those tests are skipped where no
  OpenGL 3.3 is available, as on the CI runners. CI runs everything else on Linux, macOS
  and Windows through `SurfaceCanvas`.
- OpenGL is deprecated on macOS but still shipped (4.1); the software fallback covers its
  removal.

## Addendum (2026-12-18): textures and post-processing

The GPU canvas now goes beyond the software one, on purpose:

- **Detail textures.** `Canvas.pattern` fills a polygon with a colour scaled by a repeating
  grey texture (`render/textures.py`: soil, grass, grit, rock, haze), anchored to the world
  so it scrolls with the ground. The textures are generated procedurally at start-up
  (noise built in Fourier space, which tiles seamlessly) and average mid-grey, so a fill
  keeps its colour on average and only gains detail. On the GPU they share one array
  texture, so they never split a batch.
- **Lighting.** `Canvas.shade_sphere` and `Canvas.shade_tube` light a part already drawn
  flat as a sphere or a round tube in the sun: the far side darkens and a specular
  highlight appears. Joints, the helmet, wheels, balloons, beams and pistons use them.
- **Post-processing.** `Canvas.post_process(sun)` runs once a frame after the world and
  before the HUD: bloom from the brightest parts, light shafts from the sun, a gentle
  filmic contrast curve, a little extra saturation and warm highlights over cool shadows.
- **`SurfaceCanvas` draws patterns as their flat colour and skips lighting and
  post-processing.** It
  stays fast and simple for tests, CI and `--software`. `GLCanvas(effects=False)` does
  the same, so the golden tests still check that both canvases draw the same shapes.
