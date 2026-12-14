from __future__ import annotations

from setuptools import Extension, setup
from setuptools.command.build_ext import build_ext


class C99BuildExt(build_ext):
    """Build mandatory C99 extensions with strict IEEE-754 floating-point precision."""

    def build_extensions(self) -> None:
        compiler_type = getattr(self.compiler, "compiler_type", "")
        if compiler_type == "msvc":
            extra_args = ["/O2", "/fp:precise"]
        else:
            extra_args = ["-O3", "-std=c99", "-ffp-contract=off"]
        for ext in self.extensions:
            ext.extra_compile_args = list(extra_args)
            if compiler_type != "msvc" and "m" not in ext.libraries:
                ext.libraries = [*ext.libraries, "m"]
        super().build_extensions()


EXTENSIONS = [
    Extension(
        "finhub.backtest5m._engine_c",
        sources=["src/finhub/backtest5m/_engine_c.c"],
    ),
    Extension(
        "finhub.core._stats_c",
        sources=["src/finhub/core/_stats_c.c"],
    ),
]


setup(
    ext_modules=EXTENSIONS,
    cmdclass={"build_ext": C99BuildExt},
)
