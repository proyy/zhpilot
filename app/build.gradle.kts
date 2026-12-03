plugins {
  id("com.android.application")
}

android {
  namespace = "cn.zhpilot.remote"
  compileSdk = 35

  defaultConfig {
    val coexist = providers.gradleProperty("coexist").orNull == "true"
    applicationId = if (coexist) "cn.zhpilot.remote.companion" else "cn.zhpilot.remote"
    manifestPlaceholders["appLabel"] = if (coexist) "智驾远程管理（新版）" else "智驾远程管理"
    minSdk = 26
    targetSdk = 28
    versionCode = 3
    versionName = "1.0.2"
  }

  compileOptions {
    sourceCompatibility = JavaVersion.VERSION_17
    targetCompatibility = JavaVersion.VERSION_17
  }
}

dependencies {
  implementation("com.github.mwiede:jsch:0.2.21")
  implementation("org.bouncycastle:bcprov-jdk15to18:1.87")
}
