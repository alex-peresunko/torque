"""Drive the real pygame app headless with synthetic events."""

import time
from collections.abc import Iterator
from pathlib import Path

import pygame
import pytest

from torque.app import App
from torque.domain.design import LinkKind, VehicleDesign, WheelKind
from torque.domain.parts import WheelSize
from torque.game import tutorial
from torque.game.scenes.build_scene import BuildScene
from torque.game.scenes.run_scene import RunScene
from torque.game.ui.widgets import ConfirmPrompt, ListPicker, TextPrompt
from torque.physics.session import EndReason


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[App]:
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    monkeypatch.setenv("TORQUE_HOME", str(tmp_path))
    application = App()
    yield application
    pygame.quit()


def key(k: int, mod: int = 0) -> pygame.event.Event:
    return pygame.event.Event(pygame.KEYDOWN, key=k, mod=mod, unicode="")


def frame(app: App, n: int = 1) -> None:
    for _ in range(n):
        app.scene.update(1 / 60)
        app.scene.draw(app.canvas)


def test_build_edit_run_and_back(app: App) -> None:
    build = app.scene
    assert isinstance(build, BuildScene)
    nodes_before = len(build.editor.design.nodes)

    build.handle_event(key(pygame.K_3))  # node tool
    sx, sy = build.camera.world_to_screen(3.0, 3.0)
    for etype in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP):
        build.handle_event(pygame.event.Event(etype, pos=(sx, sy), button=1))
    assert len(build.editor.design.nodes) == nodes_before + 1
    frame(app)

    # a disconnected node blocks the run
    build.handle_event(key(pygame.K_RETURN))
    assert app.scene is build
    build.handle_event(key(pygame.K_z, pygame.KMOD_CTRL))
    assert len(build.editor.design.nodes) == nodes_before

    build.handle_event(key(pygame.K_RETURN))
    run = app.scene
    assert isinstance(run, RunScene)
    frame(app, 120)
    assert run.session.distance > 1.0
    run.handle_event(key(pygame.K_m))
    frame(app, 5)
    run.handle_event(key(pygame.K_r))
    assert run.session.time < 0.2
    run.handle_event(key(pygame.K_ESCAPE))  # a live run asks first and pauses meanwhile
    assert app.scene is run and run.modal is not None
    paused = run.session.time
    frame(app, 10)
    assert run.session.time == paused
    run.handle_event(key(pygame.K_ESCAPE))  # Esc again: keep racing
    assert run.modal is None and app.scene is run
    run.handle_event(key(pygame.K_b))
    run.handle_event(key(pygame.K_RETURN))
    assert app.scene is build


def test_save_and_load_through_modals(app: App, tmp_path: Path) -> None:
    build = app.scene
    assert isinstance(build, BuildScene)
    build.handle_event(key(pygame.K_s, pygame.KMOD_CTRL))
    assert build.modal is not None
    for _ in range(len(build.editor.design.name)):
        build.handle_event(key(pygame.K_BACKSPACE))
    build.handle_event(pygame.event.Event(pygame.TEXTINPUT, text="mine"))
    frame(app)
    build.handle_event(key(pygame.K_RETURN))
    assert build.modal is None
    assert (tmp_path / "designs" / "mine.json").exists()

    build.handle_event(key(pygame.K_n, pygame.KMOD_CTRL))
    assert len(build.editor.design.nodes) == 1
    build.handle_event(key(pygame.K_o, pygame.KMOD_CTRL))
    frame(app)
    picker = build.modal
    assert isinstance(picker, ListPicker)
    for _ in range(picker.items.index("mine")):  # past the starters
        build.handle_event(key(pygame.K_DOWN))
    build.handle_event(key(pygame.K_RETURN))
    assert build.editor.design.name == "mine"


def _save_as(build: BuildScene, name: str) -> None:
    build.handle_event(key(pygame.K_s, pygame.KMOD_CTRL))
    assert isinstance(build.modal, TextPrompt)
    build.modal.text = name
    build.handle_event(key(pygame.K_RETURN))


def test_saving_over_another_design_asks_first(app: App) -> None:
    build = app.scene
    assert isinstance(build, BuildScene)
    designs = app.ctx.designs
    _save_as(build, "My car")
    assert build.modal is None
    first = designs.load("My car")
    build.editor.design.add_node(3.0, 3.0)
    _save_as(build, "My car")  # its own file: no question
    assert build.modal is None
    second = designs.load("My car")
    assert second != first

    build.handle_event(key(pygame.K_n, pygame.KMOD_CTRL))
    _save_as(build, "My_car")  # another name, but the same file
    assert isinstance(build.modal, ConfirmPrompt)
    frame(app)
    build.handle_event(key(pygame.K_ESCAPE))  # no: choose another name
    assert isinstance(build.modal, TextPrompt)
    assert designs.load("My car") == second
    build.handle_event(key(pygame.K_RETURN))
    build.handle_event(key(pygame.K_RETURN))  # yes, replace it
    assert build.modal is None
    assert len(designs.load("My car").nodes) == 1


def test_undoing_a_load_does_not_hand_over_the_loaded_file(app: App) -> None:
    build = app.scene
    assert isinstance(build, BuildScene)
    _save_as(build, "one")
    _save_as(build, "two")
    build._load("one")
    build.handle_event(key(pygame.K_z, pygame.KMOD_CTRL))
    assert build.editor.design.name == "two"
    _save_as(build, "one")
    assert isinstance(build.modal, ConfirmPrompt)


def test_broken_scores_do_not_stop_the_game(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    monkeypatch.setenv("TORQUE_HOME", str(tmp_path))
    (tmp_path / "scores.json").write_text("{broken")
    app = App()
    build = app.scene
    assert isinstance(build, BuildScene)
    assert build.status is not None and "scores.json.bad" in build.status[0]
    frame(app)
    pygame.quit()


def _click(build: BuildScene, *points: tuple[float, float]) -> None:
    """Press at the first point (design metres) and release at the last."""
    first, last = (build.camera.world_to_screen(*p) for p in (points[0], points[-1]))
    for etype, pos in (
        (pygame.MOUSEBUTTONDOWN, first),
        (pygame.MOUSEMOTION, last),
        (pygame.MOUSEBUTTONUP, last),
    ):
        build.handle_event(pygame.event.Event(etype, pos=pos, button=1))


def test_the_tutorial_builds_a_car_that_drives(app: App) -> None:
    build = app.scene
    assert isinstance(build, BuildScene)
    assert build.status is not None and "F1" in build.status[0]

    def step() -> tutorial.Step:
        frame(app)
        assert build.tutorial is not None
        return build.tutorial.step(build.editor.design)

    rear, front = tutorial.WHEELS_AT
    build.handle_event(key(pygame.K_F1))
    assert step() is tutorial.LEGS
    _click(build, tutorial.CORE_AT, rear)
    assert step() is tutorial.LEGS
    _click(build, tutorial.CORE_AT, front)
    assert step() is tutorial.TRIANGLE
    _click(build, rear, front)
    assert step() is tutorial.WHEELS
    build.handle_event(key(pygame.K_z, pygame.KMOD_CTRL))  # undo steps back
    assert step() is tutorial.TRIANGLE
    build.handle_event(key(pygame.K_y, pygame.KMOD_CTRL))
    build.handle_event(key(pygame.K_5))
    _click(build, rear)
    _click(build, front)
    assert step() is tutorial.RUN
    build.handle_event(key(pygame.K_RETURN))
    run = app.scene
    assert isinstance(run, RunScene)
    run.session.run_for(10.0)
    assert run.session.distance > 30.0
    app.open_build()
    assert step() is tutorial.IMPROVE
    build.handle_event(key(pygame.K_F1))
    assert build.tutorial is None


def test_the_tutorial_asks_before_replacing_unsaved_work(app: App) -> None:
    build = app.scene
    assert isinstance(build, BuildScene)
    build.editor.rename("precious")
    build.handle_event(key(pygame.K_F1))
    assert build.modal is not None and build.tutorial is None
    build.handle_event(key(pygame.K_RETURN))
    assert build.tutorial is not None
    build.handle_event(key(pygame.K_z, pygame.KMOD_CTRL))
    assert build.editor.design.name == "precious"


def test_a_long_load_list_scrolls(app: App) -> None:
    picked: list[str | None] = []
    picker = ListPicker("Load", [f"car {i}" for i in range(20)], picked.append)
    picker.draw(app.canvas, app.ctx.fonts)
    picker.handle_event(key(pygame.K_UP))  # wraps to the last item, scrolled into view
    assert "car 19" in [item for _, item, _ in picker._in_view()]
    picker.handle_event(pygame.event.Event(pygame.MOUSEWHEEL, y=100))
    picker.handle_event(pygame.event.Event(pygame.MOUSEWHEEL, y=-3))
    _, item, row = picker._in_view()[0]
    assert item == "car 3"
    picker.draw(app.canvas, app.ctx.fonts)
    picker.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=row.center, button=1))
    assert picked == ["car 3"]


def test_escape_asks_before_quitting(app: App) -> None:
    build = app.scene
    assert isinstance(build, BuildScene)
    app.running = True
    build.handle_event(key(pygame.K_ESCAPE))
    frame(app)
    assert build.modal is not None
    build.handle_event(key(pygame.K_ESCAPE))  # a second Esc cancels
    assert build.modal is None
    assert app.running

    build.handle_event(key(pygame.K_ESCAPE))
    build.handle_event(key(pygame.K_RETURN))
    assert build.modal is None
    assert not app.running


def test_closing_the_window_asks_only_with_unsaved_changes(app: App, tmp_path: Path) -> None:
    build = app.scene
    assert isinstance(build, BuildScene)
    app.running = True
    assert not build.has_unsaved_changes
    app.request_close()
    assert not app.running  # nothing to lose: closes at once

    app.running = True
    build.editor.rename("tweaked")
    assert build.has_unsaved_changes
    app.request_close()
    assert app.running and build.modal is not None
    build.handle_event(key(pygame.K_ESCAPE))
    assert app.running and build.modal is None

    build.handle_event(key(pygame.K_RETURN))  # to a run: closing asks there too
    run = app.scene
    assert isinstance(run, RunScene)
    app.request_close()
    assert run.modal is not None and app.running
    run.handle_event(key(pygame.K_RETURN))
    assert not app.running

    app.running = True
    run.handle_event(key(pygame.K_ESCAPE))
    run.handle_event(key(pygame.K_RETURN))
    assert app.scene is build
    build.handle_event(key(pygame.K_s, pygame.KMOD_CTRL))
    build.handle_event(key(pygame.K_RETURN))
    assert not build.has_unsaved_changes
    app.request_close()
    assert not app.running


def test_app_loop_runs_frames(app: App) -> None:
    app.run(max_frames=3)
    assert not app.running


def test_creative_parts_build_draw_and_run(app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    d = VehicleDesign(name="gadget")
    rear, front = d.add_node(-1.5, 0.7), d.add_node(1.5, 0.5)
    mid, top = d.add_node(0.0, 0.5), d.add_node(0.0, 1.5)
    core, tail = d.add_node(0.75, 1.5, is_core=True), d.add_node(-2.5, 1.5)
    base = d.connect(rear.id, mid.id, LinkKind.BEAM)
    up = d.connect(mid.id, top.id, LinkKind.BEAM)
    d.connect(rear.id, top.id, LinkKind.BEAM)
    d.connect(top.id, core.id, LinkKind.BEAM)
    d.connect(mid.id, core.id, LinkKind.BEAM)
    d.connect(mid.id, front.id, LinkKind.SKID)
    d.connect(core.id, front.id, LinkKind.PISTON)
    d.connect(top.id, tail.id, LinkKind.WING)
    d.connect(rear.id, tail.id, LinkKind.ROPE)
    d.attach_wheel(rear.id, WheelKind.MOTOR, WheelSize.LARGE)
    d.attach_wheel(front.id, WheelKind.FREE, WheelSize.SMALL)
    d.add_thruster(base.id, mid.id)
    d.add_hinge(mid.id, base.id, up.id)
    d.connect(front.id, top.id, LinkKind.BUNGEE)
    d.add_balloon(tail.id)
    d.add_gyro(base.id)

    build = app.scene
    assert isinstance(build, BuildScene)
    build.editor.replace_design(d)
    keys = (pygame.K_l, pygame.K_p, pygame.K_w, pygame.K_k, pygame.K_t, pygame.K_h)
    for k in (*keys, pygame.K_e, pygame.K_b, pygame.K_o):
        build.handle_event(key(k))
        frame(app)
    build.handle_event(key(pygame.K_RETURN))
    run = app.scene
    assert isinstance(run, RunScene)
    run.handle_event(key(pygame.K_w))
    run.handle_event(key(pygame.K_SPACE))  # light the first rocket
    frame(app, 60)
    vehicle = run.session.vehicle
    assert vehicle.actuators_on
    assert any(t.firing for t in vehicle.thrusters.values()) or vehicle.broken_count


class _Keys:
    def __init__(self, held: set[int]) -> None:
        self.held = held

    def __getitem__(self, k: int) -> bool:
        return k in self.held


def test_window_resize_relays_out_both_scenes(app: App) -> None:
    build = app.scene
    assert isinstance(build, BuildScene)
    old_view = build.viewport.copy()
    pygame.display.set_mode((1600, 900), pygame.RESIZABLE)
    app.handle_resize()
    assert app.screen.get_size() == (1600, 900)
    assert build.viewport.width > old_view.width and build.viewport.height > old_view.height
    assert build.run_button.rect.bottom == 900 - 16
    frame(app, 2)

    build.handle_event(key(pygame.K_RETURN))
    run = app.scene
    assert isinstance(run, RunScene)
    assert run.camera.viewport == (0, 0, 1600, 900)
    frame(app, 5)
    pygame.display.set_mode((1100, 700), pygame.RESIZABLE)
    app.handle_resize()
    assert run.backdrop.size == (1100, 700)
    run.session.abort()
    frame(app, 3)
    assert run.result_buttons[0].rect.centery > 350

    run.handle_event(key(pygame.K_ESCAPE))
    assert app.scene is build and build.width == 1100
    frame(app, 2)


def test_window_cannot_shrink_below_the_minimum(app: App) -> None:
    pygame.display.set_mode((600, 400), pygame.RESIZABLE)
    app.handle_resize()
    display = app.config.display
    assert app.screen.get_size() == (display.min_width, display.min_height)
    frame(app, 1)
    build = app.scene
    assert isinstance(build, BuildScene)
    rects = [b.rect for b in build.buttons]
    for i, rect in enumerate(rects):  # every tool tile and button still fits, none overlap
        assert rect.bottom <= display.min_height
        assert rect.collidelist(rects[i + 1 :]) == -1


def test_debris_flung_far_away_does_not_crash_drawing(app: App) -> None:
    build = app.scene
    assert isinstance(build, BuildScene)
    build.handle_event(key(pygame.K_RETURN))
    run = app.scene
    assert isinstance(run, RunScene)
    frame(app, 5)
    vehicle = run.session.vehicle
    link = next(lk for lk in vehicle.links.values() if lk.body is not None)
    vehicle._break(link)
    assert link.body is not None
    link.body.position = (vehicle.position[0] + 4_000.0, vehicle.position[1] + 3_000.0)
    wheel = next(iter(vehicle.wheels.values()))
    vehicle._detach(wheel)
    wheel.body.position = (-50_000.0, 20_000.0)
    run.draw(app.canvas)  # used to raise OverflowError in gfxdraw


def test_fast_forward_keeps_the_same_physics(app: App) -> None:
    def finish(speed: int) -> tuple[float, float, int]:
        app.ctx.prefs.speed = speed
        build = app.scene
        assert isinstance(build, BuildScene)
        app.open_run(build.editor.design, 3)
        run = app.scene
        assert isinstance(run, RunScene)
        frames = 0
        while run.session.result is None and frames < 20_000:
            run.update(1 / 60)
            frames += 1
        run.draw(app.canvas)
        result = run.session.result
        assert result is not None
        app.open_build()
        return result.distance_m, result.time_s, frames

    normal = finish(1)
    fast = finish(8)
    assert fast[:2] == normal[:2]
    assert fast[2] < normal[2] / 6


def test_f_cycles_the_speed_and_it_lasts_across_runs(app: App) -> None:
    build = app.scene
    assert isinstance(build, BuildScene)
    app.open_run(build.editor.design, 3)
    run = app.scene
    assert isinstance(run, RunScene)
    seen = []
    for _ in range(4):
        run.handle_event(key(pygame.K_f))
        seen.append(app.ctx.prefs.speed)
    assert seen == [2, 4, 8, 1]
    run.handle_event(key(pygame.K_f))
    run.handle_event(key(pygame.K_r))
    frame(app)
    app.open_run(build.editor.design, 3)
    assert app.ctx.prefs.speed == 2


def test_building_a_new_scene_is_not_counted_as_game_time(
    app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The slow first frame of a run (its art is built then) must not move the car."""
    run_started: list[float] = []
    real_open_run = app.open_run

    def open_run_slowly(*args: object, **kwargs: object) -> None:
        real_open_run(*args, **kwargs)  # type: ignore[arg-type]
        run = app.scene
        real_update = run.update

        def update(dt: float) -> None:
            run_started.append(dt)
            real_update(dt)

        monkeypatch.setattr(run, "update", update)
        real_draw = run.draw

        def draw(canvas: object) -> None:
            if not run_started:
                time.sleep(0.15)  # the art of the first frame
            real_draw(canvas)  # type: ignore[arg-type]

        monkeypatch.setattr(run, "draw", draw)

    build = app.build_scene
    real_build_update = build.update

    def build_update(dt: float) -> None:
        real_build_update(dt)
        open_run_slowly(build.editor.design, 4242)  # as pressing "run" does

    monkeypatch.setattr(build, "update", build_update)
    app.run(max_frames=4)
    assert run_started
    assert run_started[0] < 0.05


def _start_run(app: App) -> RunScene:
    build = app.scene
    assert isinstance(build, BuildScene)
    build.handle_event(key(pygame.K_RETURN))
    run = app.scene
    assert isinstance(run, RunScene)
    frame(app, 30)
    return run


def test_a_crash_plays_in_slow_motion_before_the_results(app: App) -> None:
    run = _start_run(app)
    ppm = run.camera.ppm
    run.session._end(EndReason.CORE_HIT_GROUND)
    frame(app)
    assert run.crash_age is not None
    assert not run.showing_results
    world_time = run.session.world.time
    frame(app, 30)  # half a second of real time...
    slow = run.session.world.time - world_time
    assert 0.08 < slow < 0.2  # ...is about a quarter of that in the world
    assert run.camera.ppm > ppm  # closing in

    frame(app, 120)  # 2.5 s in: still playing out
    assert not run.showing_results
    frame(app, 40)
    assert run.showing_results
    run.handle_event(key(pygame.K_r))
    assert run.camera.ppm == ppm


def test_a_click_skips_the_crash_slow_motion(app: App) -> None:
    run = _start_run(app)
    run.session._end(EndReason.CORE_HIT_GROUND)
    frame(app)
    run.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=(5, 5), button=1))
    assert run.showing_results


def test_a_snapping_part_briefly_slows_time(app: App) -> None:
    run = _start_run(app)
    vehicle = run.session.vehicle
    link = next(lk for lk in vehicle.links.values() if lk.body is not None)
    vehicle._break(link)
    frame(app)
    assert run.snap_age is not None
    world_time = run.session.world.time
    frame(app, 6)
    assert run.session.world.time - world_time < 0.07  # 0.1 s at full speed
    frame(app, 40)
    assert run.snap_age is None


def test_a_hard_landing_shakes_the_camera_and_it_settles(app: App) -> None:
    build = app.scene
    assert isinstance(build, BuildScene)
    build.handle_event(key(pygame.K_RETURN))
    run = app.scene
    assert isinstance(run, RunScene)
    frame(app, 10)
    assert run.shake == 0.0
    run.session.impacts.append(90.0)
    frame(app)
    assert run.shake > 0.1
    centre = (run.camera.cx, run.camera.cy)
    run.draw(app.canvas)
    assert (run.camera.cx, run.camera.cy) == centre  # the jolt is only for drawing
    frame(app, 60)
    assert run.shake == 0.0
