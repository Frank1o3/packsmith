#!/bin/bash

rm -rf "Frank Pack"

packsmith init "Frank Pack" 26.3 fabric 0.20.1
cd "Frank Pack"

# -----------------------------------------------------------------------------
# Performance and optimization
# -----------------------------------------------------------------------------
packsmith add "entity culling" mod
packsmith add "ferritecore" mod
packsmith add "lithium" mod
packsmith add "immediatelyfast" mod
packsmith add "sodium extra" mod
packsmith add "more culling" mod
packsmith add "dynamic fps" mod
packsmith add "badoptimizations" mod
packsmith add "krypton" mod
packsmith add "concurrent chunk management engine (fabric)" mod
packsmith add "debugify" mod
packsmith add "servercore" mod
packsmith add "particle core" mod
packsmith add "ixeris" mod
packsmith add "scalablelux" mod
packsmith add "modernfix-mvus" mod
packsmith add "fast noise" mod
packsmith add "fast surface" mod
packsmith add "asyncparticles" mod
packsmith add "0pack2reload" mod
packsmith add "ksyxis" mod
packsmith add "gnetum" mod
packsmith add "async logger" mod
packsmith add "better block entities" mod
packsmith add "skeleton ai fix" mod
packsmith add "async" mod
packsmith add "jasione" mod
packsmith add "lazyai" mod

# -----------------------------------------------------------------------------
# Libraries and configuration support
# -----------------------------------------------------------------------------
packsmith add "fabric api" mod
packsmith add "mod menu" mod
packsmith add "cloth config api" mod

# -----------------------------------------------------------------------------
# Maps and exploration
# -----------------------------------------------------------------------------
packsmith add "xaero's minimap" mod
packsmith add "xaero's world map" mod

# -----------------------------------------------------------------------------
# Quality of life, interface, and controls
# -----------------------------------------------------------------------------
packsmith add "cubes without borders" mod
packsmith add "remove reloading screen" mod
packsmith add "fastquit" mod
packsmith add "mouse tweaks" mod
packsmith add "spatial gui" mod
packsmith add "first-person model" mod

# -----------------------------------------------------------------------------
# Gameplay, movement, and combat
# -----------------------------------------------------------------------------
packsmith add "let me despawn" mod
packsmith add "better combat" mod
packsmith add "do a barrel roll" mod
packsmith add "sword blocking mechanics" mod
packsmith add "let me despawn" mod

# -----------------------------------------------------------------------------
# Visual effects and audio
# -----------------------------------------------------------------------------
packsmith add "lambdynamiclights" mod
packsmith add "reeses sodium options" mod
packsmith add "sound physics remastered" mod
packsmith add "presence footsteps" mod
packsmith add "falling leaves" mod
packsmith add "wavey capes" mod
packsmith add "drip sounds" mod
packsmith add "particle rain" mod

# -----------------------------------------------------------------------------
# Terrain and world generation
# -----------------------------------------------------------------------------
packsmith add "trek" mod
packsmith add "towns and towers" mod
packsmith add "lithostitched" mod
packsmith add "tectonic" mod
packsmith add "terralith" mod
packsmith add "remove stardust labs intro message" mod

# -----------------------------------------------------------------------------
# Compatibility and gameplay fixes
# -----------------------------------------------------------------------------
packsmith add "attributefix" mod
packsmith add "leaves be gone" mod

# -----------------------------------------------------------------------------
# Resource packs and connected textures
# -----------------------------------------------------------------------------
packsmith add "Fusion (connected textures)" mod
packsmith add "Fusion Block Transitions" resourcepack
packsmith add "Fusion Connected Blocks" resourcepack
packsmith add "Fusion Connected Glass" resourcepack
packsmith add "Fusion Emissive Ores" resourcepack
packsmith add "Translations for Sodium" resourcepack
packsmith add "Fluid & Foolish" resourcepack

# -----------------------------------------------------------------------------
# Private, unpublished mods
# -----------------------------------------------------------------------------
packsmith inject --client-side required --server-side required https://cdn.modrinth.com/data/T3ajKLA0/versions/q7NjHKFt/franklylib-1.3.1.jar?mr_download_reason=standalone
packsmith inject --client-side required --server-side required https://cdn.modrinth.com/data/7xAiREaW/versions/lGRPASe1/anatomica-1.4.9.jar?mr_download_reason=standalone

# -----------------------------------------------------------------------------
# Resolver preferences, extra includes, and exclusions
# -----------------------------------------------------------------------------
packsmith conflict "Punchy!" mod "Not Enough Animations" mod
packsmith include "Punchy! Moves" mod with "Punchy!" mod
packsmith exclude "Mine Little Pony" mod
packsmith exclude "ViaFabric" mod
packsmith exclude "WindLink" mod

# -----------------------------------------------------------------------------
# Resolve, download, and export
# -----------------------------------------------------------------------------
DEBUG=1 packsmith resolve --priority --override beta --include-optional
echo ""

packsmith download
echo ""

packsmith export --server
packsmith export --client
cd ..
