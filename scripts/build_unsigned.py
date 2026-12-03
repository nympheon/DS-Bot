#!/usr/bin/env python3
"""Build and verify an unsigned DS Bot IPA for iPhoneOS arm64."""

import argparse
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import tempfile
import zipfile

BUNDLE_ID = 'io.github.fei2411.dsbot'
EXPO_PROVIDERS = {'ExpoModulesCore', 'ExpoModulesJSI'}


def run(*command, **kwargs):
    subprocess.run(command, check=True, **kwargs)


def capture(*command):
    return subprocess.check_output(command, text=True)


def configure_mobile(mobile, version):
    config_path = mobile / 'app.json'
    config = json.loads(config_path.read_bytes())
    expo = config['expo']
    expo['version'] = version
    expo['ios'].update(bundleIdentifier=BUNDLE_ID, buildNumber=version)
    config_path.write_text(json.dumps(config, indent=2) + '\n', encoding='utf-8')

    manifest_path = mobile / 'package.json'
    manifest = json.loads(manifest_path.read_bytes())
    if 'expo-file-system' in manifest['dependencies']:
        # The SDK 58 prebuilt module imports symbols that its bundled core lacks.
        autolinking = manifest.setdefault('expo', {}).setdefault('autolinking', {})
        modules = autolinking.setdefault('ios', {}).setdefault('buildFromSource', [])
        if 'expo-file-system' not in modules:
            modules.append('expo-file-system')
        manifest_path.write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')


def verify_expo_runtime_imports(app, executable):
    frameworks = {
        folder.stem: folder / folder.stem
        for folder in (app / 'Frameworks').glob('*.framework')
        if (folder / folder.stem).is_file()
    }
    exports = {
        name: set(re.findall(r'^\s*0x[0-9a-fA-F]+\s+(\S+)', capture('xcrun', 'dyld_info', '-exports', binary), re.MULTILINE))
        for name, binary in frameworks.items() if name in EXPO_PROVIDERS
    }
    for binary in (executable, *frameworks.values()):
        imports = capture('xcrun', 'dyld_info', '-imports', binary)
        for symbol, provider, flags in re.findall(r'^\s*0x[0-9a-fA-F]+\s+(\S+)\s+\(from ([^)]+)\)([^\n]*)$', imports, re.MULTILINE):
            if provider in EXPO_PROVIDERS and 'weak' not in flags.lower() and symbol not in exports.get(provider, ()):
                raise ValueError(f'{binary.name} imports missing symbol {symbol} from {provider}')


def package_archive(source, archive, version, output):
    app, = (archive / 'Products' / 'Applications').glob('*.app')
    info = plistlib.loads((app / 'Info.plist').read_bytes())
    if info['CFBundleIdentifier'] != BUNDLE_ID or info['CFBundleSupportedPlatforms'] != ['iPhoneOS']:
        raise ValueError('Unexpected Bundle ID or target platform')
    if (info['CFBundleShortVersionString'], info['CFBundleVersion']) != (version, version):
        raise ValueError('The app version and build number must match the upstream release')
    executable = app / info['CFBundleExecutable']
    if capture('xcrun', 'lipo', '-archs', executable).split() != ['arm64']:
        raise ValueError('The IPA must contain an arm64 device executable')
    if not re.search(r'^\s*platform\s+IOS\s*$', capture('xcrun', 'vtool', '-show-build', executable), re.MULTILINE):
        raise ValueError('The executable targets the simulator rather than iOS devices')
    if (app / 'main.jsbundle').stat().st_size == 0:
        raise ValueError('The Release JavaScript bundle is empty')
    if (app / 'embedded.mobileprovision').exists() or (app / '_CodeSignature' / 'CodeResources').exists():
        raise ValueError('The iOS archive contains app signing data')
    verify_expo_runtime_imports(app, executable)

    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='payload-', dir=output.parent) as directory:
        staging = Path(directory)
        payload = staging / 'Payload'
        payload.mkdir()
        packaged_app = payload / app.name
        run('ditto', app, packaged_app)
        notices = packaged_app / 'OpenSourceNotices'
        notices.mkdir(exist_ok=True)
        for name in ('LICENSE', 'NOTICE'):
            shutil.copyfile(source / name, notices / f'{name}.txt')
        candidate = staging / output.name
        run('ditto', '-c', '-k', '--norsrc', '--keepParent', payload, candidate)
        with zipfile.ZipFile(candidate) as ipa:
            if ipa.testzip() is not None:
                raise ValueError('The IPA did not pass its ZIP integrity check')
        candidate.replace(output)
    print(f'Verified unsigned iPhoneOS IPA: {output}', flush=True)


def build(source, tag, output):
    version = json.loads((source / 'ds-bot' / 'package.json').read_bytes())['version']
    if tag != f'v{version}':
        raise ValueError(f'Upstream package version {version!r} does not match release {tag!r}')
    mobile = source / 'mobile'
    configure_mobile(mobile, version)
    env = dict(os.environ, CI='1', LANG='en_US.UTF-8', EXPO_NO_TELEMETRY='1', EXPO_USE_PRECOMPILED_MODULES='1')
    run('xcodebuild', '-version', env=env)
    for app_root in (source / 'link', mobile):
        run('npm', 'ci', '--no-audit', '--no-fund', cwd=app_root, env=env)
    run('npx', '--no-install', 'expo', 'prebuild', '--platform', 'ios', '--no-install', cwd=mobile, env=env)
    ios = mobile / 'ios'
    run('pod', 'install', cwd=ios, env=env)
    with tempfile.TemporaryDirectory(prefix='dsbot-ios-') as directory:
        staging = Path(directory)
        archive = staging / 'DSBot.xcarchive'
        run(
            'xcodebuild', '-workspace', 'DSBot.xcworkspace', '-scheme', 'DSBot',
            '-configuration', 'Release', '-sdk', 'iphoneos', '-destination', 'generic/platform=iOS',
            '-derivedDataPath', staging / 'DerivedData', '-archivePath', archive, 'CODE_SIGNING_ALLOWED=NO',
            '-quiet', 'archive', cwd=ios, env=env,
        )
        package_archive(source, archive, version, output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('tag')
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    build(args.source.resolve(), args.tag, args.output.resolve())
