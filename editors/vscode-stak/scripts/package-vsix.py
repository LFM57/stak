#!/usr/bin/env python3
"""Zero-dependency offline VSIX packager for `editors/vscode-stak/`.

Generates a standards-compliant VS Code `.vsix` (OPC ZIP) archive containing
`[Content_Types].xml`, `extension.vsixmanifest`, and `extension/...` without
requiring `npm` or `@vscode/vsce`.
"""

from __future__ import annotations

import argparse
import json
import sys
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

EXTENSION_FILES: tuple[str, ...] = (
    "package.json",
    "language-configuration.json",
    "extension.js",
    "README.md",
    "syntaxes/stak.tmLanguage.json",
    "snippets/stak.json",
)

CONTENT_TYPES_XML = """<?xml version="1.0" encoding="utf-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension=".json" ContentType="application/json" />
  <Default Extension=".js" ContentType="application/javascript" />
  <Default Extension=".md" ContentType="text/markdown" />
  <Default Extension=".vsixmanifest" ContentType="text/xml" />
</Types>
"""


def build_manifest_xml(pkg: dict) -> str:
    publisher = escape(str(pkg["publisher"]))
    name = escape(str(pkg["name"]))
    version = escape(str(pkg["version"]))
    display_name = escape(str(pkg.get("displayName", name)))
    description = escape(str(pkg.get("description", "")))
    categories = escape(",".join(pkg.get("categories", ["Programming Languages"])))
    tags = escape(",".join(pkg.get("keywords", [])))
    vscode_engine = escape(str(pkg.get("engines", {}).get("vscode", "^1.85.0")))

    return f"""<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011" xmlns:d="http://schemas.microsoft.com/developer/vsx-schema-design/2011">
  <Metadata>
    <Identity Language="en-US" Id="{name}" Version="{version}" Publisher="{publisher}" />
    <DisplayName>{display_name}</DisplayName>
    <Description xml:space="preserve">{description}</Description>
    <Tags>{tags}</Tags>
    <Categories>{categories}</Categories>
    <GalleryFlags>Public</GalleryFlags>
    <Properties>
      <Property Id="Microsoft.VisualStudio.Code.Engine" Value="{vscode_engine}" />
      <Property Id="Microsoft.VisualStudio.Code.ExtensionDependencies" Value="" />
      <Property Id="Microsoft.VisualStudio.Code.ExtensionPack" Value="" />
      <Property Id="Microsoft.VisualStudio.Code.ExtensionKind" Value="workspace" />
      <Property Id="Microsoft.VisualStudio.Code.LocalizedLanguages" Value="" />
    </Properties>
  </Metadata>
  <Installation>
    <InstallationTarget Id="Microsoft.VisualStudio.Code" />
  </Installation>
  <Dependencies />
  <Assets>
    <Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true" />
    <Asset Type="Microsoft.VisualStudio.Services.Content.Details" Path="extension/README.md" Addressable="true" />
  </Assets>
</PackageManifest>
"""


def package_vsix(ext_dir: Path, out_path: Path | None = None) -> Path:
    """Package `ext_dir` into a `.vsix` archive and return the output path."""
    pkg_path = ext_dir / "package.json"
    pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
    if out_path is None:
        out_path = ext_dir / f"{pkg['name']}-{pkg['version']}.vsix"

    for rel in EXTENSION_FILES:
        src = ext_dir / rel
        if not src.is_file():
            raise FileNotFoundError(f"Missing required extension file: {src}")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_xml = build_manifest_xml(pkg)

    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", CONTENT_TYPES_XML)
        zf.writestr("extension.vsixmanifest", manifest_xml)
        for rel in EXTENSION_FILES:
            zf.write(ext_dir / rel, arcname=f"extension/{rel}")

    return out_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Package the Stak VS Code extension into a .vsix archive.")
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="Destination .vsix file path (defaults to editors/vscode-stak/<name>-<version>.vsix).",
    )
    args = parser.parse_args(argv)
    ext_dir = Path(__file__).resolve().parent.parent
    out = package_vsix(ext_dir, args.output)
    print(f"Packaged {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
