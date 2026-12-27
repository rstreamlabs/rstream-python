# Changelog

## [0.10.0](https://github.com/rstreamlabs/rstream-python/compare/v0.9.0...v0.10.0) (2026-12-27)


### Features

* **tunnels:** negotiate guest access and limit delegated publication ([4ef5989](https://github.com/rstreamlabs/rstream-python/commit/4ef59894a23e9c31433b31603c5deba841cbacfc))
* **tunnels:** negotiate guest access and limit delegated publication ([0c7c627](https://github.com/rstreamlabs/rstream-python/commit/0c7c6273e3c497f1e239c3e9ad4fe73970c55215))


### Bug Fixes

* **auth:** validate guest deadlines consistently across supported Python versions ([717ec6e](https://github.com/rstreamlabs/rstream-python/commit/717ec6ec3ea8d4dd9ebc233abbca927cf878c26f))
* **tunnels:** validate guest addresses and UTF-8 byte limits before publication ([3062f81](https://github.com/rstreamlabs/rstream-python/commit/3062f810ab53d0a40cbfc16d3656105903900836))


### Documentation

* explain when to upgrade the self-hosted Engine before the SDK ([d7265c2](https://github.com/rstreamlabs/rstream-python/commit/d7265c2c1e91ef8c3e53799668fb593f7245eb92))
* show the SDK introduction on the GitHub repository page ([eea8106](https://github.com/rstreamlabs/rstream-python/commit/eea81065062494889919318edd95df85398bd7a5))

## [0.9.0](https://github.com/rstreamlabs/rstream-python/compare/v0.8.2...v0.9.0) (2026-12-12)


### Features

* issue scoped Engine tokens and obtain TURN credentials ([#31](https://github.com/rstreamlabs/rstream-python/issues/31)) ([0e14fdf](https://github.com/rstreamlabs/rstream-python/commit/0e14fdff65b8410711131681e51ec4db19d25919))
* watch typed Engine inventory through reconnects ([5fa2812](https://github.com/rstreamlabs/rstream-python/commit/5fa2812c65f8217df0c78f515523280aed8ae8a4))


### Bug Fixes

* keep unbound TURN bearers off saved management endpoints ([5390499](https://github.com/rstreamlabs/rstream-python/commit/539049995a7509ebe14395c6e96fba8ec8f051d6))
* read the TURN allocation hint from the signed PAT header ([3afc5ca](https://github.com/rstreamlabs/rstream-python/commit/3afc5ca5f9e13d78ffde8e1c4382df9f85b6e59e))
* recognize relay allocation on scoped personal tokens ([1f7452b](https://github.com/rstreamlabs/rstream-python/commit/1f7452bf03342827f0d005a48cfd289d96524f8a))
* retry inventory after EOF during a WebSocket handshake ([030da35](https://github.com/rstreamlabs/rstream-python/commit/030da3521e947dea87c1195bc7ad8a2bac958d21))


### Documentation

* run the FastAPI example directly from the first guide ([7430b06](https://github.com/rstreamlabs/rstream-python/commit/7430b06d02ba6ac145f6c4aadd9db5f58e3e6161))

## [0.8.2](https://github.com/rstreamlabs/rstream-python/compare/v0.8.1...v0.8.2) (2026-11-22)


### Documentation

* align async SDK onboarding and framework prerequisites ([a0167fe](https://github.com/rstreamlabs/rstream-python/commit/a0167feb3a3e96134b1635ad60f3d7633838d2f9))
* align repository guidance and agent entry points ([90348b3](https://github.com/rstreamlabs/rstream-python/commit/90348b36b038b0d861cf88d1c085436d6e73272a))
* clarify Python certificate trust and current capabilities ([f2e2d8f](https://github.com/rstreamlabs/rstream-python/commit/f2e2d8ff3419ea029292ec778af4d8f9129d9895))
* clarify Python setup and verified engine tests ([0cd7ac8](https://github.com/rstreamlabs/rstream-python/commit/0cd7ac8b688c8347805627f08cbf41864d6feb7e))
* describe remaining Python transport and lifecycle work ([465d2a4](https://github.com/rstreamlabs/rstream-python/commit/465d2a4546d4d8c4ce6b79e18534a8b89ba45b73))
* document supported webhook events and fix field table ([d9241b0](https://github.com/rstreamlabs/rstream-python/commit/d9241b0e51a2941df79836263d9b4a413190a809))
* keep public references independent of private repositories ([c5a9704](https://github.com/rstreamlabs/rstream-python/commit/c5a9704ca33f71ef0a932f01450c7b8b39712c14))
* link CLI installation before Python setup ([9d74403](https://github.com/rstreamlabs/rstream-python/commit/9d744034806dfd5e3fc9aae280d5afb3e2dcab6d))
* name the maintainer CI and release guide explicitly ([75f0b8e](https://github.com/rstreamlabs/rstream-python/commit/75f0b8ec6c36a79aae08ab193517ff782a32e3f4))

## [0.8.1](https://github.com/rstreamlabs/rstream-python/compare/v0.8.0...v0.8.1) (2026-11-06)


### Bug Fixes

* generate stable hostnames on the managed project domain ([#23](https://github.com/rstreamlabs/rstream-python/issues/23)) ([b331e9a](https://github.com/rstreamlabs/rstream-python/commit/b331e9a0f6e98ddacc7d6eda839e194cf92c28c5))

## [0.8.0](https://github.com/rstreamlabs/rstream-python/compare/v0.7.0...v0.8.0) (2026-10-28)


### Features

* **http:** expose optional tunnel CORS policies ([#19](https://github.com/rstreamlabs/rstream-python/issues/19)) ([06fe21c](https://github.com/rstreamlabs/rstream-python/commit/06fe21c70e24df3a61b611d8c7fbffebd065dbac))


### Documentation

* keep CORS guidance focused on usage ([#21](https://github.com/rstreamlabs/rstream-python/issues/21)) ([cbd572e](https://github.com/rstreamlabs/rstream-python/commit/cbd572ebc2806e4f43848d65fde6cb0555d4f329))

## [0.7.0](https://github.com/rstreamlabs/rstream-python/compare/v0.6.1...v0.7.0) (2026-10-10)


### Features

* discover and authenticate the Engine HTTP API with mTLS ([8a4fa00](https://github.com/rstreamlabs/rstream-python/commit/8a4fa008c16ccf819dc1b123beeb824bf29948f9))
* discover and authenticate the Engine HTTP API with mTLS ([d99cb75](https://github.com/rstreamlabs/rstream-python/commit/d99cb7564474af974ce4f09e02a05467df30c34e))

## [0.6.1](https://github.com/rstreamlabs/rstream-python/compare/v0.6.0...v0.6.1) (2026-08-15)


### Bug Fixes

* **release:** validate Python package metadata ([3334245](https://github.com/rstreamlabs/rstream-python/commit/3334245a09f2826ccd970df432f3a03d2af3d577))
* **release:** validate Python package metadata ([b4cdea5](https://github.com/rstreamlabs/rstream-python/commit/b4cdea5d8acc147545daf3a977d1991f80069060))

## [0.6.0](https://github.com/rstreamlabs/rstream-python/compare/v0.5.0...v0.6.0) (2026-08-15)


### Features

* **runtime:** negotiate bounded control liveness ([8f41108](https://github.com/rstreamlabs/rstream-python/commit/8f41108c7f57d837e605c5156a8046bc6fc25603))
* **runtime:** negotiate bounded control liveness ([0e39636](https://github.com/rstreamlabs/rstream-python/commit/0e396369421a8f023f3fc42a78a68c9240309201))


### Bug Fixes

* **runtime:** parallelize bounded proxy handshakes ([397f0cd](https://github.com/rstreamlabs/rstream-python/commit/397f0cdd0fda7329bf709f331ee0408551118e02))
* **runtime:** preserve payloads across control loss ([37cfd47](https://github.com/rstreamlabs/rstream-python/commit/37cfd474dc1d4fc1ebfca58e9260b1506bd92f27))

## [0.5.0](https://github.com/rstreamlabs/rstream-python/compare/v0.4.0...v0.5.0) (2026-08-01)


### Features

* **edge:** release region-aware Python tunnels ([61250d2](https://github.com/rstreamlabs/rstream-python/commit/61250d2750d090434d01eee1c1da3495c348506b))
* **edge:** support region-aware tunnels ([095356a](https://github.com/rstreamlabs/rstream-python/commit/095356a17d6a841d460f82453c837e8e3b4b3b45))


### Bug Fixes

* **api:** align project routing metadata ([1f7d26a](https://github.com/rstreamlabs/rstream-python/commit/1f7d26a7de428e6e6a32c8fac523858626927f85))
* **edge:** allow cross-region routing for every protocol ([7626e8d](https://github.com/rstreamlabs/rstream-python/commit/7626e8dc0f815182393d423a09add57333673c31))


### Documentation

* organize internal documentation ([b46829d](https://github.com/rstreamlabs/rstream-python/commit/b46829d97e05403cb5c4b24260a8701bc1f9b509))

## [0.4.0](https://github.com/rstreamlabs/rstream-python/compare/v0.3.0...v0.4.0) (2026-07-18)


### Features

* add published TCP tunnels ([f1b2e89](https://github.com/rstreamlabs/rstream-python/commit/f1b2e89d1a5baf26b13b72e069c982335d7af934))

## [0.3.0](https://github.com/rstreamlabs/rstream-python/compare/v0.2.0...v0.3.0) (2026-07-11)


### Features

* add automatic transport and datagram delivery metadata ([344a6f2](https://github.com/rstreamlabs/rstream-python/commit/344a6f2d27a00090fe40df8a3ecb70eceadf2524))

## [0.2.0](https://github.com/rstreamlabs/rstream-python/compare/v0.1.1...v0.2.0) (2026-06-25)


### Features

* add engine API watch and stable domains support ([eb41f8c](https://github.com/rstreamlabs/rstream-python/commit/eb41f8c20babfa3222d8510e5e49d2cc97ede221))

## [0.1.1](https://github.com/rstreamlabs/rstream-python/releases/tag/v0.1.1) (2026-06-16)


### Bug Fixes

* handle asyncio timeouts on Python 3.10 ([a645485](https://github.com/rstreamlabs/rstream-python/commit/a645485de5285424eba983fd85675d13379d6aad))

## 0.1.0

- Initial Python SDK for rstream bytestream tunnels.
- Added async runtime client, control channel, tunnel creation, private dial,
  local forwarding, ASGI helper, shared config resolution, webhook signature
  verification, tests, examples, and CI.
