{ lib, pkgs }:

let
  pythonPkgs = pkgs.python3Packages;
in
pythonPkgs.buildPythonApplication {
  pname = "everest-basecamp-linux";
  version = "0.2.0";
  pyproject = true;

  src = lib.cleanSourceWith {
    src = ./.;
    filter =
      path: type:
      let
        base = baseNameOf (toString path);
      in
      base != ".git"
      && base != "__pycache__"
      && base != ".pytest_cache"
      && base != ".mypy_cache"
      && base != "result"
      && !(lib.hasSuffix ".pyc" base);
  };

  build-system = [ pythonPkgs.setuptools ];

  dependencies = with pythonPkgs; [
    pyside6
    pillow
    psutil
  ];

  nativeBuildInputs = [
    pkgs.qt6.wrapQtAppsHook
    pkgs.copyDesktopItems
  ];

  buildInputs = with pkgs.qt6; [
    qtbase
    qtwayland
    qtsvg
  ];

  dontWrapQtApps = true;

  preFixup = ''
    makeWrapperArgs+=("''${qtWrapperArgs[@]}")
  '';

  desktopItems = [
    (pkgs.makeDesktopItem {
      name = "everest-basecamp";
      exec = "everest-basecamp gui";
      icon = "everest-basecamp";
      desktopName = "Everest Base Camp";
      genericName = "Keyboard Configurator";
      comment = "Configure Mountain Everest Max lighting, macros, display keys, and Media Dock";
      categories = [ "Settings" "HardwareSettings" "Utility" ];
    })
  ];

  postInstall = ''
    install -Dm644 assets/everest-basecamp.svg $out/share/icons/hicolor/scalable/apps/everest-basecamp.svg
  '';

  nativeCheckInputs = with pythonPkgs; [
    pytestCheckHook
  ];

  pytestFlagsArray = [ "-v" ];

  meta = with lib; {
    description = "Native Linux control suite for the Mountain Everest Max keyboard";
    license = licenses.gpl3Only;
    platforms = platforms.linux;
    mainProgram = "everest-basecamp";
  };
}
