"""Пути приложения для исходников и собранного exe."""

from pathlib import Path
import sys


def _is_frozen():
    return bool(getattr(sys, "frozen", False))


def data_root():
    """Папка для конфигов, кэшей, моделей и экспорта."""
    if _is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def resource_root():
    """Папка со встроенными ресурсами (промпты, иконки)."""
    if _is_frozen() and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return data_root()


ROOT = data_root()


def resource_path(*parts):
    return resource_root().joinpath(*parts)
