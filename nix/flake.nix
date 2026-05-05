{
  description = "ansa-kg — minimal plugin-extensible knowledge graph";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
  };

  outputs = { self, nixpkgs, ... }: let
    system = "x86_64-linux";
    pkgs = nixpkgs.legacyPackages.${system};
  in {
    packages.${system} = {
      default = pkgs.callPackage ./package.nix { };
      ansa-kg = self.packages.${system}.default;
    };

    nixosModules.default = { lib, ... }: {
      imports = [ ./module.nix ];
      services.ansa.package = lib.mkDefault self.packages.${system}.default;
    };

    # Convenience for `nix run` / `nix shell`.
    apps.${system}.default = {
      type = "app";
      program = "${self.packages.${system}.default}/bin/ansa";
    };
  };
}
