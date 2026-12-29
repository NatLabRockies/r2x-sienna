# Changelog

## [0.5.2](https://github.com/NatLabRockies/r2x-sienna/compare/v0.5.1...v0.5.2) (2026-12-29)


### Bug Fixes

* include power load on system translation for z2n workflows ([#58](https://github.com/NatLabRockies/r2x-sienna/issues/58)) ([23e4e7d](https://github.com/NatLabRockies/r2x-sienna/commit/23e4e7dc205ea57c5ec21af141e0255a366c7b26))
* normalize time series resolution metadata during export ([#54](https://github.com/NatLabRockies/r2x-sienna/issues/54)) ([13296ad](https://github.com/NatLabRockies/r2x-sienna/commit/13296ad9f7eef50b1bc0212d7dc4e3f91698e685))

## [0.5.1](https://github.com/NatLabRockies/r2x-sienna/compare/v0.5.0...v0.5.1) (2026-11-26)


### Bug Fixes

* add generator base power requirement ([#50](https://github.com/NatLabRockies/r2x-sienna/issues/50)) ([dcbd01d](https://github.com/NatLabRockies/r2x-sienna/commit/dcbd01d9e5a03a832ade7a628645ff95d0c83615))
* address general transformer component translation compatibility with psy ([#53](https://github.com/NatLabRockies/r2x-sienna/issues/53)) ([9e82d87](https://github.com/NatLabRockies/r2x-sienna/commit/9e82d875e8e9c994c9b8f48c16262c6a7776980e))


### Documentation

* align Sienna guides with R2X documentation ([#42](https://github.com/NatLabRockies/r2x-sienna/issues/42)) ([0c643fd](https://github.com/NatLabRockies/r2x-sienna/commit/0c643fdbdc5709a7954ad916f244e77b90ecaff5))

## [0.5.0](https://github.com/NatLabRockies/r2x-sienna/compare/v0.4.2...v0.5.0) (2026-09-15)


### Features

* update models to match latest psy codebase and resolve upgrader behavior for such updates ([#39](https://github.com/NatLabRockies/r2x-sienna/issues/39)) ([0fe18a4](https://github.com/NatLabRockies/r2x-sienna/commit/0fe18a41778143a11f3e60bc177c448c9efab70b))
* update r2x-sienna models to match latest psy codebase ([#34](https://github.com/NatLabRockies/r2x-sienna/issues/34)) ([1a7a2a7](https://github.com/NatLabRockies/r2x-sienna/commit/1a7a2a7db49b882bc3a0049507e9f8fd50bab5ea))


### Bug Fixes

* address file formatting from broken codebase ([#37](https://github.com/NatLabRockies/r2x-sienna/issues/37)) ([85c4208](https://github.com/NatLabRockies/r2x-sienna/commit/85c420848b09c3cbd4fc76aa818d4793d3bfa43d))
* remove uuid migration issue and original hps ts creation ([#36](https://github.com/NatLabRockies/r2x-sienna/issues/36)) ([b71c3d2](https://github.com/NatLabRockies/r2x-sienna/commit/b71c3d25f30253042cc47e35395c844f0446486d))

## [0.4.2](https://github.com/NatLabRockies/r2x-sienna/compare/v0.4.1...v0.4.2) (2026-08-11)


### Bug Fixes

* remove load scaling ([#32](https://github.com/NatLabRockies/r2x-sienna/issues/32)) ([14df215](https://github.com/NatLabRockies/r2x-sienna/commit/14df2150fc795762209d988d9ef452dc9ed9cf04))

## [0.4.1](https://github.com/NatLabRockies/r2x-sienna/compare/v0.4.0...v0.4.1) (2026-08-10)


### Bug Fixes

* preserve time series scaling metadata ([#28](https://github.com/NatLabRockies/r2x-sienna/issues/28)) ([0d9529a](https://github.com/NatLabRockies/r2x-sienna/commit/0d9529aa947b944b43705a381db2e613b0c3d339))
* storage unit ([#25](https://github.com/NatLabRockies/r2x-sienna/issues/25)) ([69d48b0](https://github.com/NatLabRockies/r2x-sienna/commit/69d48b0d1a5488435dad8284157d1ce2effecb71))
* test fix ([#29](https://github.com/NatLabRockies/r2x-sienna/issues/29)) ([7c6b3f9](https://github.com/NatLabRockies/r2x-sienna/commit/7c6b3f99447c2cca7e9a68e703fddbafdff3a017))

## [0.4.0](https://github.com/NatLabRockies/r2x-sienna/compare/v0.3.0...v0.4.0) (2026-06-25)


### Features

* add new types of load for r2x-psse use matching ([#10](https://github.com/NatLabRockies/r2x-sienna/issues/10)) ([c39397d](https://github.com/NatLabRockies/r2x-sienna/commit/c39397d0c2ae0a7079526ee6cf03a5261bc18da1))


### Bug Fixes

* **models:** sync hydro and reserve schemas ([#14](https://github.com/NatLabRockies/r2x-sienna/issues/14)) ([73afc09](https://github.com/NatLabRockies/r2x-sienna/commit/73afc09fd1636011f6efe3fe4668a82399ffb9c8))

## [0.3.0](https://github.com/NatLabRockies/r2x-sienna/compare/v0.2.1...v0.3.0) (2026-05-25)


### Features

* add scaling factor multiplier handler for psy4/5 time series up… ([#43](https://github.com/NatLabRockies/r2x-sienna/issues/43)) ([2c1ceb6](https://github.com/NatLabRockies/r2x-sienna/commit/2c1ceb6ed4a710d33fa8c0f74d1ede70fa0085b8))
* add source component to sienna gen models ([#42](https://github.com/NatLabRockies/r2x-sienna/issues/42)) ([ef95329](https://github.com/NatLabRockies/r2x-sienna/commit/ef953295f28f9a96435e6012dd1fbc1c51211da3))
* implement documentation for models, units and configurations ([#8](https://github.com/NatLabRockies/r2x-sienna/issues/8)) ([e407c35](https://github.com/NatLabRockies/r2x-sienna/commit/e407c35106d5da5a7d73b01cac722928ca588c45))


### Bug Fixes

* fix test on initial geographic info logic ([b21a8eb](https://github.com/NatLabRockies/r2x-sienna/commit/b21a8eb822252386b3dda8a055e52eeedd57f2e4))
* run formatter ([2147bd9](https://github.com/NatLabRockies/r2x-sienna/commit/2147bd9d491391ab7366d77a59f4d8542d49448e))
* update the data upgrader to handle psy4 diff format ([bbb696c](https://github.com/NatLabRockies/r2x-sienna/commit/bbb696ccedf8288fee837499227abed425eb21d2))
* update the data upgrader to handle psy4 diff format ([4aa4e57](https://github.com/NatLabRockies/r2x-sienna/commit/4aa4e579c9e200ea2884b04ca8fc2c5f3faa327c))

## [0.2.1](https://github.com/NatLabRockies/r2x-sienna/compare/v0.2.0...v0.2.1) (2026-04-06)


### Documentation

* adding more creative readme ([#32](https://github.com/NatLabRockies/r2x-sienna/issues/32)) ([7a7bf74](https://github.com/NatLabRockies/r2x-sienna/commit/7a7bf7438ab26a44e1952b3c9d49d8a57176790a))

## [0.2.0](https://github.com/NatLabRockies/r2x-sienna/compare/v0.1.0...v0.2.0) (2026-04-06)


### Features

* transfer supplemental attributes to exported system ([#23](https://github.com/NatLabRockies/r2x-sienna/issues/23)) ([50441c2](https://github.com/NatLabRockies/r2x-sienna/commit/50441c2300e677c548b917a01cca54314fad8577))


### Bug Fixes

* fix bug in plugin spec for exporter ([#21](https://github.com/NatLabRockies/r2x-sienna/issues/21)) ([c469be8](https://github.com/NatLabRockies/r2x-sienna/commit/c469be85f6257622cc6695edd183dc207eed2751))
* fix migration of time series format for psy compatibility ([#30](https://github.com/NatLabRockies/r2x-sienna/issues/30)) ([e87e3d7](https://github.com/NatLabRockies/r2x-sienna/commit/e87e3d7d0b3b773f7dfb30de416f177056b96ed3))
* fixes and additions for Sienna exporter ([#17](https://github.com/NatLabRockies/r2x-sienna/issues/17)) ([b7ae9d3](https://github.com/NatLabRockies/r2x-sienna/commit/b7ae9d34216ffe36c1931e798527a10810068e8f))
* prek and CI ([#31](https://github.com/NatLabRockies/r2x-sienna/issues/31)) ([38b035d](https://github.com/NatLabRockies/r2x-sienna/commit/38b035d752691df496a02800e4e291489e9a3d9f))
* update impdedance correction data psy key ([#29](https://github.com/NatLabRockies/r2x-sienna/issues/29)) ([f958f45](https://github.com/NatLabRockies/r2x-sienna/commit/f958f45038e03b582c84d925bb51f4bf4cd1b059))
* update tests and related sienna to plexos translation issues ([#12](https://github.com/NatLabRockies/r2x-sienna/issues/12)) ([b4ab9b6](https://github.com/NatLabRockies/r2x-sienna/commit/b4ab9b648b21e99ce834c3ec0725aecdeb4f6513))
* update thermal fuel enums and add missing conformity field for l… ([#20](https://github.com/NatLabRockies/r2x-sienna/issues/20)) ([1eeca90](https://github.com/NatLabRockies/r2x-sienna/commit/1eeca90275c8fd9bcb78930242670d76894fb56f))
* Update upgrader HY and PS ([#27](https://github.com/NatLabRockies/r2x-sienna/issues/27)) ([2772782](https://github.com/NatLabRockies/r2x-sienna/commit/277278225d276127cc8d14f208a4ceb11d6ba2fc))
* updating failing ci jobs ([#28](https://github.com/NatLabRockies/r2x-sienna/issues/28)) ([91f106f](https://github.com/NatLabRockies/r2x-sienna/commit/91f106f40b11a73be3459af3211c8edb90210f28))

## 0.1.0 (2025-11-19)


### Miscellaneous Chores

* Force a specific version ([451fd66](https://github.com/NatLabRockies/r2x-sienna/commit/451fd661c8f1cd62f6055c1c0e3fc5ab67c73ca1))
