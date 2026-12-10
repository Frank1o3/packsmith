#!/bin/bash

rm -rf "Frank Pack"

packsmith init "Frank Pack" 26.3 fabric 0.20.1
cd "Frank Pack"

# client mods & some are server side compatible
packsmith add "entity culling" mod
packsmith add "ferritecore" mod
packsmith add "lithium" mod
packsmith add "immediatelyfast" mod
packsmith add "sodium extra" mod
packsmith add "more culling" mod
packsmith add "dynamic fps" mod
packsmith add "badoptimizations" mod
packsmith add "krypton" mod
packsmith add "cubes without borders" mod
packsmith add "concurrent chunk management engine (fabric)" mod
packsmith add "debugify" mod
packsmith add "remove reloading screen" mod
packsmith add "let me despawn" mod
packsmith add "fastquit" mod
packsmith add "servercore" mod
packsmith add "particle core" mod
packsmith add "ixeris" mod
packsmith add "scalablelux" mod
packsmith add "modernfix-mvus" mod
packsmith add "fast noise" mod
packsmith add "asyncparticles" mod
packsmith add "ksyxis" mod
packsmith add "gnetum" mod
packsmith add "async logger" mod
packsmith add "better block entities" mod
packsmith add "skeleton ai fix" mod
packsmith add "async" mod
packsmith add "jasione" mod
packsmith add "lazyai" mod
packsmith add "fabric api" mod
packsmith add "mod menu" mod
packsmith add "cloth config api" mod
packsmith add "lambdynamiclights" mod
packsmith add "xaero's minimap" mod
packsmith add "xaero's world map" mod
packsmith add "sound physics remastered" mod
packsmith add "mouse tweaks" mod
packsmith add "presence footsteps" mod
packsmith add "falling leaves" mod
packsmith add "let me despawn" mod
packsmith add "attributefix" mod
packsmith add "wavey capes" mod
packsmith add "leaves be gone" mod
packsmith add "do a barrel roll" mod
packsmith add "punchy!" mod
packsmith add "punchy! moves" mod
packsmith add "better combat" mod
packsmith add "spatial gui" mod
packsmith add "sword blocking mechanics" mod
packsmith add "first-person model" mod
packsmith add "drip sounds" mod
packsmith add "particle rain" mod
packsmith add "trek" mod
packsmith add "lithostitched" mod
packsmith add "tectonic" mod
packsmith add "terralith" mod
packsmith add "Terralith: Restoned" mod
packsmith add "remove stardust labs intro message" mod
packsmith add "reeses sodium options" mod
packsmith add "Fusion (connected textures)" mod
packsmith add "Franklylib" mod

packsmith add "Fusion Block Transitions" resourcepack
packsmith add "Fusion Connected Blocks" resourcepack
packsmith add "Fusion Connected Glass" resourcepack
packsmith add "Fusion Emissive Ores" resourcepack
packsmith add "Translations for Sodium" resourcepack
packsmith add "Fluid & Foolish" resourcepack

packsmith inject --client-side required --server-side required https://cdn.modrinth.com/data/T3ajKLA0/versions/q7NjHKFt/franklylib-1.3.1.jar?mr_download_reason=standalone
packsmith inject --client-side required --server-side required https://cdn.modrinth.com/data/T3ajKLA0/versions/q7NjHKFt/franklylib-1.3.1.jar?mr_download_reason=standalone

packsmith resolve
echo ""

packsmith download
echo ""

packsmith export --server
packsmith export --client
cd ..
