// Execute current TypeScript in memory; no product build/dist mutation.
const path = require('node:path')
const { Module } = require('node:module')
const { buildSync } = require('esbuild')
module.exports = function load(name, mocks = {}) {
  const filename = path.resolve(__dirname, '../src', name + '.ts')
  const mod = new Module(filename)
  mod.filename = filename
  mod.paths = Module._nodeModulePaths(path.dirname(filename))
  const real = mod.require.bind(mod)
  mod.require = name => Object.hasOwn(mocks, name) ? mocks[name] : real(name)
  mod._compile(buildSync({ entryPoints: [filename], bundle: true, platform: 'node', format: 'cjs', write: false,
    external: ['electron', 'electron-updater'], logLevel: 'silent' }).outputFiles[0].text, filename)
  return mod.exports
}
