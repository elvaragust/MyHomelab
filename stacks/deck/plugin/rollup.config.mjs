import commonjs from "@rollup/plugin-commonjs";
import nodeResolve from "@rollup/plugin-node-resolve";
import typescript from "@rollup/plugin-typescript";

const sdPlugin = "com.example.homelab.sdPlugin";
const plugins = () => [typescript(), nodeResolve({ browser: false, exportConditions: ["node"], preferBuiltins: true }), commonjs()];

export default [
	{
		// The plugin itself — Stream Deck runs this file with its bundled Node.js.
		input: "src/plugin.ts",
		output: { file: `${sdPlugin}/bin/plugin.js`, format: "es" },
		plugins: [
			...plugins(),
			{
				name: "emit-module-package-file",
				generateBundle() {
					this.emitFile({ fileName: "package.json", source: `{ "type": "module" }`, type: "asset" });
				},
			},
		],
	},
	{
		// Rendering + view logic only, for scripts/preview.mjs (no Stream Deck needed).
		input: "src/preview-entry.ts",
		output: { file: "build/preview-lib.js", format: "es" },
		plugins: plugins(),
	},
];
