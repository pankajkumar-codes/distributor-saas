// Guards for the Android project that can run without the Android SDK (CI's `android` job and locally).
// Fails with a list of every problem found.
import { createHash } from "node:crypto";
import { readFileSync, existsSync } from "node:fs";

const here = new URL("..", import.meta.url);
const read = (p) => readFileSync(new URL(p, here), "utf8");
const problems = [];

// 1. Every dependency pinned exactly, as in web/.
const pkg = JSON.parse(read("package.json"));
for (const [name, v] of Object.entries({ ...pkg.dependencies, ...pkg.devDependencies, ...pkg.overrides })) {
  if (!/^\d+\.\d+\.\d+$/.test(v)) problems.push(`package.json: ${name} is "${v}", pin an exact version`);
}

// 2. The committed manifest is the production one. `CAP_TARGET=demo npx cap sync` adds a cleartext network config;
//    it must never be committed or shipped.
const manifest = read("android/app/src/main/AndroidManifest.xml");
if (manifest.includes("networkSecurityConfig") && process.env.CAP_TARGET !== "demo") {
  problems.push("AndroidManifest.xml has networkSecurityConfig (a demo sync was committed): run `npx cap sync android`");
}
if (!manifest.includes('android:allowBackup="false"')) problems.push("AndroidManifest.xml must keep allowBackup=false");
if (/android:debuggable/.test(manifest)) problems.push("AndroidManifest.xml must not set android:debuggable");

// 3. app.config.json is complete; appId is a valid Android application id.
const app = JSON.parse(read("app.config.json"));
for (const key of ["appId", "appName", "webHost"]) if (!app[key]) problems.push(`app.config.json: ${key} is empty`);
if (app.appId && !/^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$/.test(app.appId)) problems.push(`app.config.json: appId "${app.appId}" is not a valid application id`);
if (app.webHost && !/^[a-z0-9.-]+$/.test(app.webHost)) problems.push(`app.config.json: webHost "${app.webHost}" must be a bare host name`);

// 4. No signing material in the tree.
for (const p of ["android/app/release.keystore", "android/app/upload.keystore", "android/keystore.properties", "android/app/google-services.json"]) {
  if (existsSync(new URL(p, here))) problems.push(`${p} must not be in the repository`);
}

// 5. The Gradle wrapper is the one Gradle published. The distribution is checked by Gradle itself against
//    distributionSha256Sum; the committed wrapper jar is checked here. Values from https://gradle.org/release-checksums/.
//    When the Gradle version changes, update both from that page.
const WRAPPER_JAR_SHA256 = { "9.8.2": "3b8a25775a69158b5ad2b1d17a80a88dc7b40a352a73eb27d06c612a7ce68e98" };
const wrapper = read("android/gradle/wrapper/gradle-wrapper.properties");
const gradleVersion = /gradle-([\d.]+)-(?:all|bin)\.zip/.exec(wrapper)?.[1];
if (!/^distributionSha256Sum=[0-9a-f]{64}$/m.test(wrapper)) problems.push("gradle-wrapper.properties: distributionSha256Sum is missing");
const jarSha = createHash("sha256").update(readFileSync(new URL("android/gradle/wrapper/gradle-wrapper.jar", here))).digest("hex");
if (!WRAPPER_JAR_SHA256[gradleVersion]) problems.push(`no published wrapper jar checksum pinned for Gradle ${gradleVersion}: add it to WRAPPER_JAR_SHA256`);
else if (WRAPPER_JAR_SHA256[gradleVersion] !== jarSha) problems.push(`gradle-wrapper.jar sha256 ${jarSha} is not Gradle ${gradleVersion}'s published wrapper jar`);

// 6. A release build (RELEASE=1) must not use placeholders.
if (process.env.RELEASE === "1") {
  if (/placeholder|example/.test(app.appId) || /\.invalid$|example/.test(app.webHost)) problems.push("app.config.json still has placeholder values; set the real id and host first");
  if (!/^https:\/\/[a-z0-9.-]+$/.test(process.env.VITE_API_ORIGIN ?? "")) problems.push("VITE_API_ORIGIN must be the https API origin for a release build");
}

if (problems.length) {
  console.error(problems.map((p) => `- ${p}`).join("\n"));
  process.exit(1);
}
console.log("mobile config ok");
