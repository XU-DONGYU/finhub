from __future__ import annotations

import warnings
from setuptools import Extension, setup
from setuptools.command.build_ext import build_ext
from setuptools.errors import CCompilerError, ExecError, PlatformError


class OptionalBuildExt(build_ext):
    """Build C99 extensions when a compiler is available; fall back gracefully otherwise."""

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
        try:
            super().build_extensions()
        except (CCompilerError, ExecError, PlatformError, OSError) as exc:
            warnings.warn(
                f"Optional C99 acceleration extensions could not be compiled ({exc}); "
                "falling back to pure-Python implementations.",
                RuntimeWarning,
                stacklevel=2,
            )

    def build_extension(self, ext: Extension) -> None:
        try:
            super().build_extension(ext)
        except (CCompilerError, ExecError, PlatformError, OSError) as exc:
            warnings.warn(
                f"Optional C99 extension {ext.name!r} failed to build ({exc}); "
                "falling back to pure-Python implementation.",
                RuntimeWarning,
                stacklevel=2,
            )


EXTENSIONS = [
    Extension(
        "finhub.backtest5m._engine_c",
        sources=["src/finhub/backtest5m/_engine_c.c"],
        optional=True,
    ),
    Extension(
        "finhub.core._stats_c",
        sources=["src/finhub/core/_stats_c.c"],
        optional=True,
    ),
]


setup(
    ext_modules=EXTENSIONS,
    cmdclass={"build_ext": OptionalBuildExt},
)
