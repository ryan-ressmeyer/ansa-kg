{ lib
, callPackage
, callPackages
, python312
, stdenv
, autoPatchelfHook
, zlib
, buildNpmPackage
, symlinkJoin
, pyproject-nix
, uv2nix
, pyproject-build-systems
}:

# ─────────────────────────────────────────────────────────────────────
# ansa-kg — uv workspace built into a slim application via uv2nix,
# with the SvelteKit web shell built via buildNpmPackage and bundled
# alongside under share/ansa/web.
#
# Pipeline:
#   loadWorkspace → mkPyprojectOverlay (wheel-preferring)
#                 → compose with build-system overlay + repo overrides
#                 → mkVirtualEnv → mkApplication      (Python app)
#   buildNpmPackage(web/) → static SvelteKit output    (Web shell)
#   symlinkJoin → final package: bin/ansa + share/ansa/web/
#
# uv2nix reads `uv.lock` directly: every wheel/sdist becomes a normal
# nix derivation hashed from the lockfile. No FOD, no vendor tarball,
# no manual hash bumps when `uv.lock` changes.
#
# OCRMYPDF / PyMuPDF
# ------------------
# ocrmypdf is intentionally NOT a Python dep; the systemd unit prepends
# `pkgs.ocrmypdf` to PATH. PyMuPDF ships a manylinux wheel with bundled
# MuPDF .so blobs — autoPatchelfHook rewrites their rpath so libstdc++
# and zlib resolve from the nix store.
#
# WEB SHELL
# ---------
# `ansa serve` reads ANSA_WEB_BUILD (set by the NixOS module to
# ${package}/share/ansa/web) and mounts it at /. The npm prebuild hook
# runs scripts/build-plugin-registry.js which scans ../plugins/*/web/
# manifests — that's why we source the whole repo, not just web/.
# ─────────────────────────────────────────────────────────────────────

let
  workspaceSrc = lib.cleanSourceWith {
    src = ../.;
    filter = path: type:
      let base = baseNameOf (toString path); in
      !(lib.hasSuffix ".db" base)
      && !(lib.hasSuffix ".db-journal" base)
      && base != ".venv"
      && base != "__pycache__"
      && base != ".pytest_cache"
      && base != ".ruff_cache"
      && base != ".mypy_cache"
      && base != "node_modules"
      && base != "build"
      && base != "dist"
      && base != ".git";
  };

  workspace = uv2nix.lib.workspace.loadWorkspace {
    workspaceRoot = ../.;
  };

  overlay = workspace.mkPyprojectOverlay {
    sourcePreference = "wheel";
  };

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

  app = (callPackages pyproject-nix.build.util { }).mkApplication {
    inherit venv;
    package = pythonSet.ansa-cli;
  };

  # SvelteKit static build. We source the whole workspace because the
  # npm prebuild hook (scripts/build-plugin-registry.js) walks
  # ../plugins/*/web/manifest.js to assemble the plugin slot registry.
  webBuild = buildNpmPackage {
    pname = "ansa-web";
    version = "0.1.0";
    src = workspaceSrc;
    sourceRoot = "source/web";

    # Updated by Nix on first build (and on any package-lock.json change).
    npmDepsHash = "sha256-IXVx3AZYiScd4BaSV/zEhSdwLakQR2EQ2zJlGTk0i6g=";

    installPhase = ''
      runHook preInstall
      mkdir -p $out
      cp -r build/* $out/
      runHook postInstall
    '';
  };

in

symlinkJoin {
  name = "ansa-kg";
  paths = [ app ];
  postBuild = ''
    mkdir -p $out/share/ansa
    cp -r ${webBuild} $out/share/ansa/web
  '';
  meta = (app.meta or {}) // {
    mainProgram = "ansa";
    description = "ansa-kg: minimal plugin-extensible knowledge graph";
  };
}
