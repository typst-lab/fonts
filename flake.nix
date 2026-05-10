{
  description = "Managed font set for Typst and desktop use";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

    font-artifacts = {
      url = "github:typst-lab/fonts/fonts";
      flake = false;
    };
  };

  outputs =
    { self, nixpkgs, font-artifacts }:
    let
      systems = [
        "aarch64-darwin"
        "x86_64-darwin"
        "aarch64-linux"
        "x86_64-linux"
      ];

      forAllSystems = nixpkgs.lib.genAttrs systems;

      mkFontsPackage =
        pkgs:
        pkgs.stdenvNoCC.mkDerivation {
          pname = "typst-lab-fonts";
          version = "unstable";

          src = font-artifacts;

          dontConfigure = true;
          dontBuild = true;

          installPhase = ''
            runHook preInstall

            mkdir -p "$out/share/fonts/truetype"
            mkdir -p "$out/share/fonts/opentype"

            find "$src" -type f -name '*.ttf' -exec cp -v {} "$out/share/fonts/truetype/" \;
            find "$src" -type f -name '*.otf' -exec cp -v {} "$out/share/fonts/opentype/" \;

            runHook postInstall
          '';

          meta = with pkgs.lib; {
            description = "Typst Lab managed font collection";
            platforms = platforms.all;
          };
        };

      mkFontCheck =
        pkgs:
        pkgs.writeShellApplication {
          name = "typst-lab-font-check";

          runtimeInputs = with pkgs; [
            fontconfig
            gnugrep
            findutils
            typst
          ];

          text = ''
            echo "== fontconfig matches =="
            fc-match serif || true
            fc-match sans-serif || true
            fc-match monospace || true

            echo
            echo "== managed families in fontconfig =="
            fc-list | grep -Ei 'Lora|LXGW|WenKai|Maple|Source Han' || true

            echo
            echo "== Typst discovered fonts =="
            typst fonts | grep -Ei 'Lora|LXGW|WenKai|Maple|Source Han' || true
          '';
        };
    in
    {
      packages = forAllSystems (
        system:
        let
          pkgs = import nixpkgs { inherit system; };
        in
        {
          default = mkFontsPackage pkgs;
          typst-lab-fonts = mkFontsPackage pkgs;
          font-check = mkFontCheck pkgs;
        }
      );

      apps = forAllSystems (
        system:
        let
          pkgs = import nixpkgs { inherit system; };
        in
        {
          font-check = {
            type = "app";
            program = "${mkFontCheck pkgs}/bin/typst-lab-font-check";
          };
        }
      );

      homeModules.default =
        { pkgs, ... }:
        {
          home.packages = [
            self.packages.${pkgs.stdenv.hostPlatform.system}.typst-lab-fonts
            self.packages.${pkgs.stdenv.hostPlatform.system}.font-check
          ];

          fonts.fontconfig.enable = true;
        };
    };
}
