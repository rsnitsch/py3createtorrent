#!/bin/sh
sudo apt-get update

# buildtorrent
sudo apt-get install buildtorrent

# mkbrr
sudo apt-get install golang
go install github.com/autobrr/mkbrr@latest
export PATH=$PATH:$(go env GOPATH)/bin

# mktorrent
sudo apt-get install mktorrent

# py3createtorrent
uv tool install py3createtorrent --prerelease=allow --upgrade

# torf-cli
uv tool install torf-cli --upgrade

# torrenttools
mkdir -p ~/.local/bin
wget -O ~/.local/bin/torrenttools https://github.com/fbdtemme/torrenttools/releases/latest/download/torrenttools-0.6.2-linux-x86_64.AppImage
chmod +x ~/.local/bin/torrenttools
sudo apt install libfuse2t64

# transmission-create
sudo apt-get install transmission-cli
