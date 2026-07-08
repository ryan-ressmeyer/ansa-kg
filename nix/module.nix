{ config, lib, pkgs, ... }:

let
  cfg = config.services.ansa;

  defaultDataDir = "/var/lib/ansa";
  usingDefaultDataDir = cfg.dataDir == defaultDataDir;

  dbUrl = "sqlite:///${cfg.dbPath}";

  baseEnv = {
    ANSA_AUTO_MIGRATE = "0";        # daemon verifies head; preStart owns upgrades
    ANSA_STORAGE_ROOT = cfg.storageDir;
    ANSA_DB_URL       = dbUrl;
    ANSA_SOCKET       = cfg.socketPath;
    ANSA_WEB_BUILD    = "${cfg.package}/share/ansa/web";
    XDG_RUNTIME_DIR   = "/run/ansa";
    HOME              = cfg.dataDir;
  };
in
{
  options.services.ansa = {
    enable = lib.mkEnableOption "ansa-kg knowledge-graph daemon";

    package = lib.mkOption {
      type = lib.types.package;
      description = "ansa-kg package providing bin/ansa.";
    };

    dataDir = lib.mkOption {
      type = lib.types.path;
      default = defaultDataDir;
      description = ''
        Persistent state directory. SQLite DB, plugin storage, and
        per-plugin caches live under here. With the default value
        systemd manages it via `StateDirectory=ansa` under DynamicUser;
        overriding to a path outside /var/lib/ansa (e.g. /tank/ansa)
        requires the operator to set `User`/`Group` themselves and
        ensure the chosen path is writable by that user — see your
        host's service wiring for an example.
      '';
    };

    storageDir = lib.mkOption {
      type = lib.types.path;
      default = "${cfg.dataDir}/storage";
      defaultText = lib.literalExpression ''"''${cfg.dataDir}/storage"'';
      description = "ANSA_STORAGE_ROOT — plugin file storage root.";
    };

    dbPath = lib.mkOption {
      type = lib.types.path;
      default = "${cfg.dataDir}/graph.db";
      defaultText = lib.literalExpression ''"''${cfg.dataDir}/graph.db"'';
      description = "Path to the SQLite database file.";
    };

    socketPath = lib.mkOption {
      type = lib.types.path;
      default = "/run/ansa/ansa.sock";
      description = "Unix domain socket the daemon listens on.";
    };

    host = lib.mkOption {
      type = lib.types.str;
      default = "127.0.0.1";
      description = "TCP bind address. 0.0.0.0 to listen on all interfaces (combine with `tailnetOnly` for tailscale-only access).";
    };

    port = lib.mkOption {
      type = lib.types.port;
      default = 7327;
      description = "TCP port for the HTTP API.";
    };

    openFirewall = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = ''
        Open `port` in the firewall. When `tailnetOnly = true` the port
        is opened only on `tailscale0`; otherwise it's opened in the
        global allowlist.
      '';
    };

    tailnetOnly = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "When opening the firewall, restrict the rule to the tailscale0 interface.";
    };

    ollamaService = lib.mkOption {
      type = lib.types.nullOr lib.types.str;
      default = null;
      example = "ollama.service";
      description = ''
        Name of a systemd unit providing the Ollama embedding endpoint.
        When set, ansa.service gains `Wants=`/`After=` on it so embed
        enrichment finds the model server alive at startup. Plain
        ordering — no hard binding.
      '';
    };

    environment = lib.mkOption {
      type = lib.types.attrsOf lib.types.str;
      default = { };
      example = lib.literalExpression ''
        {
          ANSA_AUTO_EMBED      = "1";
          ANSA_UNPAYWALL_EMAIL = "you@example.com";  # enables PDF auto-fetch via Unpaywall
        }
      '';
      description = ''
        Extra environment variables for the unit. Merged after the
        module's defaults, so this overrides them. Note `ANSA_AUTO_MIGRATE`
        defaults to `"0"` (preStart owns migrations) — override with care.

        For automatic PDF retrieval after DOI/arXiv imports, set
        `ANSA_UNPAYWALL_EMAIL` (required for the Unpaywall resolver; the
        other resolvers — Crossref `link`, OpenAlex, Europe PMC, arXiv,
        bioRxiv — work without it). Disable entirely with
        `ANSA_PDF_FETCH = "0"`.
      '';
    };
  };

  config = lib.mkIf cfg.enable {
    # Export the socket path to user shells so the `ansa` CLI defaults
    # to the running daemon. Without this, the CLI falls through to its
    # in-process fallback and opens a separate, default DB — which is
    # almost never what the user wants on a deployment host. Users not
    # in the `ansa` group will need to `unset ANSA_SOCKET` to reach the
    # in-process path.
    environment.sessionVariables.ANSA_SOCKET = cfg.socketPath;

    networking.firewall = lib.mkMerge [
      (lib.mkIf (cfg.openFirewall && !cfg.tailnetOnly) {
        allowedTCPPorts = [ cfg.port ];
      })
      (lib.mkIf (cfg.openFirewall && cfg.tailnetOnly) {
        interfaces.tailscale0.allowedTCPPorts = [ cfg.port ];
      })
    ];

    systemd.services.ansa = {
      description = "ansa-kg knowledge-graph daemon";
      wantedBy = [ "multi-user.target" ];
      after = [ "network.target" ]
        ++ lib.optional (cfg.ollamaService != null) cfg.ollamaService;
      wants = lib.optional (cfg.ollamaService != null) cfg.ollamaService;

      # ocrmypdf shells out to ghostscript + tesseract; pdfminer/poppler
      # comes in via ocrmypdf's runtime closure. Keep the venv free of
      # these C dep chains and put them on PATH instead.
      path = [
        pkgs.ocrmypdf
        pkgs.ghostscript
        pkgs.tesseract
      ];

      environment = baseEnv // cfg.environment;

      preStart = ''
        # Apply pending alembic migrations. Hard-fails if the migration
        # itself errors; with ANSA_AUTO_MIGRATE=0 at runtime, missing
        # migrations would crash the daemon — so the preStart step is
        # the single canonical place schema upgrades happen.
        ${lib.getExe cfg.package} db migrate --db ${lib.escapeShellArg dbUrl}
      '';

      serviceConfig = {
        Type = "exec";
        ExecStart = lib.concatStringsSep " " [
          (lib.getExe cfg.package)
          "serve"
          "--socket" cfg.socketPath
          "--host"   cfg.host
          "--port"   (toString cfg.port)
          "--db"     dbUrl
        ];
        Restart = "on-failure";
        RestartSec = "5s";

        # State + runtime dirs (ownership handled by systemd).
        RuntimeDirectory = "ansa";
        RuntimeDirectoryMode = "0750";
      } // lib.optionalAttrs usingDefaultDataDir {
        StateDirectory = "ansa";
        StateDirectoryMode = "0700";
      } // lib.optionalAttrs (!usingDefaultDataDir) {
        ReadWritePaths = [ cfg.dataDir ];
      } // {
        # Hardening
        DynamicUser = true;
        NoNewPrivileges = true;
        ProtectSystem = "strict";
        ProtectHome = true;
        PrivateTmp = true;
        PrivateDevices = true;
        ProtectKernelTunables = true;
        ProtectKernelModules = true;
        ProtectControlGroups = true;
        RestrictAddressFamilies = [ "AF_UNIX" "AF_INET" "AF_INET6" ];
        RestrictNamespaces = true;
        LockPersonality = true;
        MemoryDenyWriteExecute = false;  # PyMuPDF JIT needs W+X mappings
        SystemCallArchitectures = "native";
        UMask = "0077";
      };
    };
  };
}
