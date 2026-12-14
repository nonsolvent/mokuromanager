"""Both models' .html are one viewer: bokuno's template, copied into the mokuro fork."""


def test_best_and_fast_pages_use_the_same_viewer():
    from bokuno.html import TEMPLATE as fast
    from mokuro.legacy.overlay_generator import TEMPLATE as best

    assert best == fast, "Copy bokuno's html.py TEMPLATE into the fork's mokuro/legacy/overlay_generator.py"
