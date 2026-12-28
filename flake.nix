{
  description = "Native Linux control suite for the Mountain Everest Max keyboard";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
  };

  outputs = { self, nixpkgs }:
    let
      supportedSystems = [ "x86_64-linux" "aarch64-linux" ];
      forAllSystems = f:
        nixpkgs.lib.genAttrs supportedSystems (system: f nixpkgs.legacyPackages.${system});
    in
    {
      packages = forAllSystems (pkgs: {
        default = pkgs.callPackage ./default.nix { };
        everest-basecamp-linux = pkgs.callPackage ./default.nix { };
      });

      devShells = forAllSystems (pkgs: {
        default = pkgs.mkShell {
          packages = with pkgs; [
            (python3.withPackages (ps: with ps; [
              pyside6
              pillow
              psutil
              pytest
              mypy
              black
              pylint
            ]))
            qt6.qtwayland
          ];
        };
      });

      nixosModules.default = { config, lib, pkgs, ... }:
        let
          cfg = config.services.everest-basecamp;
          pkg = self.packages.${pkgs.stdenv.hostPlatform.system}.default;
        in
        {
          options.services.everest-basecamp = {
            enable = lib.mkEnableOption "Mountain Everest Max Base Camp Linux daemon and GUI";
            package = lib.mkOption {
              type = lib.types.package;
              default = pkg;
              description = "The everest-basecamp-linux package to install.";
            };
          };

          config = lib.mkIf cfg.enable {
            services.udev.packages = [
              (pkgs.writeTextDir "lib/udev/rules.d/70-everest-max.rules" (
                builtins.readFile ./packaging/70-everest-max.rules
              ))
            ];

            environment.systemPackages = [
              cfg.package
              pkgs.playerctl
            ];

            systemd.user.services.everest-basecamp = {
              description = "Mountain Everest Max Base Camp Daemon";
              after = [ "graphical-session.target" "pipewire.service" ];
              wantedBy = [ "default.target" ];
              serviceConfig = {
                Environment = "PATH=/run/current-system/sw/bin:/run/wrappers/bin";
                ExecStart = "${cfg.package}/bin/everest-basecamp daemon";
                Restart = "on-failure";
                RestartSec = "5s";
              };
            };
          };
        };
    };
}
