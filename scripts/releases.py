#!/usr/bin/env python3
"""Resolve a DS Bot release and publish its unsigned device build."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

UPSTREAM = 'Fei-Craft/DS-Bot'
UPSTREAM_URL = f'https://github.com/{UPSTREAM}'
STABLE_TAG = re.compile(r'v[0-9]+\.[0-9]+\.[0-9]+')


def run(*command):
    subprocess.run(command, check=True)


def github_json(endpoint, *options):
    return json.loads(subprocess.check_output(['gh', 'api', endpoint, *options], text=True))


def check_tag(tag):
    if STABLE_TAG.fullmatch(tag) is None:
        raise ValueError(f'Expected a stable release tag like v0.4.5, got {tag!r}')


def resolve_tag(tag):
    ref = f'refs/tags/{tag}'
    peeled = f'{ref}^{{}}'
    output = subprocess.check_output(
        ['git', 'ls-remote', '--exit-code', f'{UPSTREAM_URL}.git', ref, peeled], text=True,
    )
    sha_by_ref = {name: sha for sha, name in (line.split() for line in output.splitlines())}
    sha = sha_by_ref.get(peeled, sha_by_ref.get(ref, ''))
    if re.fullmatch(r'[0-9a-f]{40}', sha) is None:
        raise ValueError(f'Could not resolve {tag} to an upstream commit')
    return sha


def release_names(tag, sha):
    return f'ios-{tag}-{sha[:12]}', f'DS-Bot-{tag.removeprefix("v")}-iOS-Unsigned.ipa'


def find_release(repository, release_tag):
    pages = github_json(f'repos/{repository}/releases?per_page=100', '--paginate', '--slurp')
    return next((release for page in pages for release in page if release['tag_name'] == release_tag), None)


def find_asset(release, filename):
    return next((asset for asset in release['assets'] if asset['name'] == filename), None)


def plan(repository, requested_tag):
    if requested_tag:
        check_tag(requested_tag)
    latest = github_json(f'repos/{UPSTREAM}/releases/latest')
    is_latest = not requested_tag or requested_tag == latest['tag_name']
    release = latest if is_latest else github_json(f'repos/{UPSTREAM}/releases/tags/{requested_tag}')
    tag = release['tag_name']
    check_tag(tag)
    if release['draft'] or release['prerelease'] or (requested_tag and tag != requested_tag):
        raise ValueError(f'{tag} is not the requested published stable release')
    sha = resolve_tag(tag)
    release_tag, ipa = release_names(tag, sha)
    existing = find_release(repository, release_tag)
    asset = find_asset(existing, ipa) if existing else None
    done = existing is not None and not existing['draft'] and asset is not None and asset['state'] == 'uploaded'
    return {
        'tag': tag, 'sha': sha, 'release_tag': release_tag, 'ipa': ipa,
        'latest': str(is_latest).lower(), 'build': str(not done).lower(),
    }


def release_notes(tag, sha, ipa):
    with ipa.open('rb') as stream:
        checksum = hashlib.file_digest(stream, 'sha256').hexdigest()
    return '\n'.join([
        'Independent unsigned build for iPhone and iPad, ready for manual signing.',
        '',
        f'- Upstream [DS Bot {tag}]({UPSTREAM_URL}/releases/tag/{tag})',
        f'- Source commit [`{sha}`]({UPSTREAM_URL}/commit/{sha})',
        '- Bundle ID `io.github.fei2411.dsbot`',
        f'- SHA-256 `{checksum}`',
    ])


def publish(repository, tag, sha, is_latest, ipa):
    release_tag, filename = release_names(tag, sha)
    if ipa.name != filename or not ipa.is_file():
        raise ValueError(f'Expected the validated package {filename}')
    existing = find_release(repository, release_tag)
    latest_flag = f'--latest={str(is_latest).lower()}'
    if existing is not None:
        asset = find_asset(existing, filename)
        if asset is None or asset['state'] != 'uploaded':
            run('gh', 'release', 'edit', release_tag, '--repo', repository, '--notes', release_notes(tag, sha, ipa))
            args = ['gh', 'release', 'upload', release_tag, str(ipa), '--repo', repository]
            if asset is not None:
                args.append('--clobber')
            run(*args)
        if existing['draft']:
            run('gh', 'release', 'edit', release_tag, '--repo', repository, '--draft=false', latest_flag)
        return

    # The default branch can advance while a macOS build is running.
    run(
        'gh', 'release', 'create', release_tag, str(ipa), '--repo', repository,
        '--title', f'DS Bot {tag} iOS (unsigned)',
        '--notes', release_notes(tag, sha, ipa), latest_flag,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    resolve = commands.add_parser('plan')
    resolve.add_argument('--tag', default='')
    upload = commands.add_parser('publish')
    upload.add_argument('tag')
    upload.add_argument('sha')
    upload.add_argument('latest', choices=['true', 'false'])
    upload.add_argument('ipa', type=Path)
    args = parser.parse_args()
    repository = os.environ['GITHUB_REPOSITORY']
    if args.command == 'plan':
        result = plan(repository, args.tag)
        with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as output:
            for name, value in result.items():
                output.write(f'{name}={value}\n')
        action = 'Build' if result['build'] == 'true' else 'Already published'
        print(f"{action}: {result['tag']} ({result['sha'][:12]})")
    else:
        publish(repository, args.tag, args.sha, args.latest == 'true', args.ipa)


if __name__ == '__main__':
    main()
