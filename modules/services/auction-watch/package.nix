# auction-watch — nightly equipment-auction collector with a Keep/Maybe/Skip
# rules filter and a photo-grid page. Not in nixpkgs; the application is
# vendored in ./app and built here. No secrets.
{ lib, python3Packages, nodejs }:

python3Packages.buildPythonApplication {
  pname = "auction-watch";
  version = "0.1.0";
  pyproject = true;

  src = ./app;

  build-system = [ python3Packages.setuptools ];

  dependencies = with python3Packages; [ httpx pydantic ];

  # nodejs: test_page syntax-checks the rendered page's script, because one
  # bad quote in it disables every button while the Python tests stay green.
  nativeCheckInputs = [ python3Packages.pytestCheckHook nodejs ];
  pytestFlags = [ "tests/" ];

  pythonImportsCheck = [ "auction_watch" "auction_watch.cli" "auction_watch.sources.hibid" "auction_watch.sources.govdeals" "auction_watch.geo" ];

  postInstall = ''
    pkg="$out/${python3Packages.python.sitePackages}/auction_watch"
    for f in data/page.html data/config.example.toml data/rules.example.toml data/zip3.json; do
      if [ ! -s "$pkg/$f" ]; then
        echo "auction-watch: $f missing from the wheel" >&2
        exit 1
      fi
    done
  '';

  meta = with lib; {
    description = "Nightly equipment-auction collector with a rules filter and a fast photo grid";
    mainProgram = "auction-watch";
    platforms = platforms.linux;
  };
}
