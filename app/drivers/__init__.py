"""上游驱动包。新增上游只需在本包加一个继承 BaseDriver 的类，registry 自动发现。"""

from .base import BaseDriver, all_drivers, driver_choices, get_driver  # noqa: F401

__all__ = ["BaseDriver", "all_drivers", "driver_choices", "get_driver"]