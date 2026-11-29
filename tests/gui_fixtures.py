"""Общие фикстуры Tk и ожидание фоновой операции."""

import time

import pytest


@pytest.fixture(scope="session")
def tk_root():
    import tkinter as tk

    try:
        root = tk.Tk()
    except tk.TclError as error:
        message = str(error)
        if message == "no display name and no $DISPLAY environment variable" or message.startswith(
            "couldn't connect to display "
        ):
            pytest.skip(f"Tk display is unavailable: {error}")
        raise
    root.withdraw()
    try:
        yield root
    finally:
        root.destroy()


@pytest.fixture
def app(tk_root, monkeypatch):
    import tkinter as tk

    from GridVisualization.gui import GridGeneratorApp

    window = tk.Toplevel(tk_root)
    window.withdraw()
    application = GridGeneratorApp(window)
    application.errors = []
    monkeypatch.setattr(
        "GridVisualization.gui.messagebox.showerror", lambda *args, **kwargs: application.errors.append(args)
    )
    try:
        yield application
    finally:
        application.close()


def finish_generation(app):
    deadline = time.monotonic() + 30
    while app.busy and time.monotonic() < deadline:
        app.root.update()
        time.sleep(0.01)
    assert not app.busy, "Background operation did not finish"


@pytest.fixture
def generated_app(app):
    app.layout_var.set("По окружностям")
    app.generate()
    assert app.busy
    finish_generation(app)
    assert not app.errors
    return app
