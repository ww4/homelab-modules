# auction-watch — collects open equipment-auction lots every night, sorts
# them Keep / Maybe / Skip with an editable rules file, downloads each lot's
# photos, and publishes one dense photo-grid page at <subdomain>.<domain>
# with thumbs up/down that are recorded for tuning the rules.
#
# Sources: HiBid and GovDeals, each through the search API its own pages
# call; no login, no bidding. See ./app/README.md.
#
# What to collect (categories, centre ZIP and radius) lives in
# <stateDir>/config.toml and the rules in <stateDir>/rules.toml. Both are
# created from the packaged examples on the first run and are the operator's
# data from then on: this module never overwrites them.
#
# ⚠️ POLITENESS. One request at a time, 5 s apart (both sites' robots.txt
# Crawl-delay), photos 0.5 s apart from the image CDN. A 401/403/429 or a
# challenge page STOPS that source for the night and notifies; it never
# retries harder or rotates anything.
{ config, lib, pkgs, ... }:

let
  cfg = config.homelab.auctionWatch;
  auction-watch = pkgs.callPackage ./package.nix { };
  ownUser = cfg.user == "auction-watch";
  group = if ownUser then "auction-watch" else config.users.users.${cfg.user}.group;
  hardening = {
    ProtectSystem = "strict";
    ReadWritePaths = [ cfg.stateDir ];
    ProtectHome = true;
    PrivateTmp = true;
    PrivateDevices = true;
    NoNewPrivileges = true;
    RestrictAddressFamilies = [ "AF_INET" "AF_INET6" "AF_UNIX" ];
    RestrictNamespaces = true;
    LockPersonality = true;
    MemoryDenyWriteExecute = true;
    SystemCallArchitectures = "native";
    CapabilityBoundingSet = [ ];
  };
in
{
  imports = [ ../../options.nix ];

  options.homelab.auctionWatch = {
    subdomain = lib.mkOption {
      type = lib.types.str;
      default = "auctions";
      description = "Host label for the page, as <subdomain>.<homelab.domain>.";
    };

    stateDir = lib.mkOption {
      type = lib.types.str;
      default = "/var/lib/auction-watch";
      description = ''
        config.toml, rules.toml, the lot database, and www/ (the page and
        every downloaded photo, served by nginx).
      '';
    };

    user = lib.mkOption {
      type = lib.types.str;
      default = "auction-watch";
      description = "Account the runs execute as. The default creates a system user.";
    };

    schedule = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      default = [ "*-*-* 02:30:00" ];
      description = ''
        systemd OnCalendar times for a collection run. Nightly is the
        intent: a run walks every configured category at 5 s a request.
      '';
    };

    port = lib.mkOption {
      type = lib.types.port;
      default = 3342;
      description = "Loopback port for the vote endpoint behind /api/ on the same vhost.";
    };

    notifyCommand = lib.mkOption {
      type = lib.types.nullOr lib.types.str;
      default = null;
      example = "/run/current-system/sw/bin/notify";
      description = ''
        Run as `<command> <title> <body>` when a source is blocked, errors,
        or returns zero lots (a broken collector, not a quiet market).
      '';
    };
  };

  config = {
    users.users = lib.mkIf ownUser {
      auction-watch = { isSystemUser = true; group = "auction-watch"; home = cfg.stateDir; description = "auction-watch"; };
    };
    users.groups = lib.mkIf ownUser { auction-watch = { }; };

    # nginx reads www/ as "other"; the database and rules stay the owner's.
    systemd.tmpfiles.rules = [
      "d ${cfg.stateDir} 0755 ${cfg.user} ${group} -"
      "d ${cfg.stateDir}/www 0755 ${cfg.user} ${group} -"
    ];

    environment.systemPackages = [ auction-watch ];

    systemd.services.auction-watch = {
      description = "auction-watch: collect lots, apply rules, fetch photos, render the page";
      after = [ "network-online.target" ];
      wants = [ "network-online.target" ];
      environment.AUCTION_WATCH_HOME = cfg.stateDir;
      serviceConfig = hardening // {
        Type = "oneshot";
        User = cfg.user;
        Group = group;
        UMask = "0022";
        ExecStart = lib.escapeShellArgs ([ (lib.getExe auction-watch) "collect" ]
          ++ lib.optionals (cfg.notifyCommand != null) [ "--notify-cmd" cfg.notifyCommand ]);
        TimeoutStartSec = "4h";
        Nice = 10;
      };
    };

    systemd.timers.auction-watch = {
      wantedBy = [ "timers.target" ];
      timerConfig = {
        OnCalendar = cfg.schedule;
        Persistent = true;
        RandomizedDelaySec = "15min";
      };
    };

    # Votes. Unauthenticated like the page; loopback only, behind the vhost's
    # own source gating (nginx-access).
    systemd.services.auction-watch-web = {
      description = "auction-watch: vote endpoint for the page";
      wantedBy = [ "multi-user.target" ];
      after = [ "network.target" ];
      environment.AUCTION_WATCH_HOME = cfg.stateDir;
      serviceConfig = hardening // {
        ExecStart = lib.escapeShellArgs [ (lib.getExe auction-watch) "serve" "--port" (toString cfg.port) ];
        User = cfg.user;
        Group = group;
        Restart = "on-failure";
        RestartSec = "5s";
      };
    };

    services.nginx.virtualHosts."${cfg.subdomain}.${config.homelab.domain}" = {
      forceSSL = true;
      enableACME = true;
      acmeRoot = null;
      root = "${cfg.stateDir}/www";
      locations."/" = {
        index = "index.html";
        # The page changes every night; a cached copy would hide new lots.
        extraConfig = ''add_header Cache-Control "no-cache";'';
      };
      # A photo file is written once and never replaced.
      locations."/photos/".extraConfig = ''
        expires 30d;
        add_header Cache-Control "public, immutable";
      '';
      locations."/api/" = {
        proxyPass = "http://127.0.0.1:${toString cfg.port}";
        recommendedProxySettings = true;
      };
    };
  };
}
