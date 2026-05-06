{ lib
, callPackage
, callPackages
, python312
, stdenv
, autoPatchelfHook
, zlib
, pyproject-nix
, uv2nix
, pyproject-build-systems
}:

# ─────────────────────────────────────────────────────────────────────
# ansa-kg — uv workspace built into a slim application via uv2nix.
#
# uv2nix reads `uv.lock` directly: every wheel/sdist becomes a normal
# nix derivation hashed from the lockfile. No FOD, no vendor tarball,
# no manual hash bumps when `uv.lock` changes.
#
# Pipeline:
#   loadWorkspace → mkPyprojectOverlay (wheel-preferring)
#                 → compose with build-system overlay + repo overrides
#                 → mkVirtualEnv (full venv from workspace.deps.default)
#                 → mkApplication (slim symlink-only output exposing bin/)
#
# OCRMYPDF / PyMuPDF
# ------------------
# ocrmypdf is intentionally NOT a Python dep; the systemd unit prepends
# `pkgs.ocrmypdf` to PATH. PyMuPDF ships a manylinux wheel with bundled
# MuPDF .so blobs — autoPatchelfHook rewrites their rpath so libstdc++
# and zlib resolve from the nix store.
# ─────────────────────────────────────────────────────────────────────

let
  workspace = uv2nix.lib.workspace.loadWorkspace {
    workspaceRoot = ../.;
  };

  # Prefer prebuilt wheels — sidesteps build-system overrides for
  # almost every dep. Sdists are still allowed for packages that don't
  # publish wheels.
  overlay = workspace.mkPyprojectOverlay {
    sourcePreference = "wheel";
  };

  # Repo-specific fixups. Keep minimal; add entries when build or
  # runtime failures surface.
  pyprojectOverrides = final: prev: {
    pymupdf = prev.pymupdf.overrideAttrs (old: {
      nativeBuildInputs = (old.nativeBuildInputs or []) ++ [ autoPatchelfHook ];
      buildInputs = (old.buildInputs or []) ++ [ stdenv.cc.cc.lib zlib ];
    });

    # pylatexenc 2.10 sdist uses setuptools but doesn't declare it in
    # its build-system.requires. Inject setuptools as a build dep.
    pylatexenc = prev.pylatexenc.overrideAttrs (old: {
      nativeBuildInputs = (old.nativeBuildInputs or [])
        ++ final.resolveBuildSystem { setuptools = [ ]; };
    });
  };

  python = python312;

  pythonSet =
    (callPackage pyproject-nix.build.packages { inherit python; }).overrideScope
      (lib.composeManyExtensions [
        pyproject-build-systems.overlays.default
        overlay
        pyprojectOverrides
      ]);

  venv = pythonSet.mkVirtualEnv "ansa-env" workspace.deps.default;
in

(callPackages pyproject-nix.build.util { }).mkApplication {
  inherit venv;
  package = pythonSet.ansa-cli;
}
