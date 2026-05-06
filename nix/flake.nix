{
  description = "ansa-kg — minimal plugin-extensible knowledge graph";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";

    pyproject-nix = {
      url = "github:pyproject-nix/pyproject.nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    uv2nix = {
      url = "github:pyproject-nix/uv2nix";
      inputs.pyproject-nix.follows = "pyproject-nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    pyproject-build-systems = {
      url = "github:pyproject-nix/build-system-pkgs";
      inputs.pyproject-nix.follows = "pyproject-nix";
      inputs.uv2nix.follows = "uv2nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs = { self, nixpkgs, pyproject-nix, uv2nix, pyproject-build-systems, ... }: let
    system = "x86_64-linux";
    pkgs = nixpkgs.legacyPackages.${system};
  in {
    packages.${system} = {
      default = pkgs.callPackage ./package.nix {
        inherit pyproject-nix uv2nix pyproject-build-systems;
      };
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
