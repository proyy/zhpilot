plugins {
  id("com.android.application")
}

android {
  namespace = "cn.zhpilot.remote"
  compileSdk = 35

  defaultConfig {
    applicationId = "cn.zhpilot.remote"
    minSdk = 26
    targetSdk = 28
    versionCode = 1
    versionName = "1.0.0"
  }

  compileOptions {
    sourceCompatibility = JavaVersion.VERSION_17
    targetCompatibility = JavaVersion.VERSION_17
  }
}

dependencies {
  implementation("com.github.mwiede:jsch:0.2.21")
}
