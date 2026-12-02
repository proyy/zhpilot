package cn.zhpilot.remote;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.SeekBar;
import android.widget.Switch;
import android.widget.TextView;

import com.jcraft.jsch.Channel;
import com.jcraft.jsch.ChannelExec;
import com.jcraft.jsch.ChannelSftp;
import com.jcraft.jsch.HostKey;
import com.jcraft.jsch.HostKeyRepository;
import com.jcraft.jsch.JSch;
import com.jcraft.jsch.JSchException;
import com.jcraft.jsch.Session;

import org.json.JSONObject;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class MainActivity extends Activity {
  private static final int PICK_PACKAGE = 42;
  private final ExecutorService worker = Executors.newSingleThreadExecutor();
  private final Map<String, ParamSlider> sliders = new LinkedHashMap<>();
  private final Map<String, Double> values = new LinkedHashMap<>();

  private EditText hostInput, portInput, userInput, passwordInput, privateKeyInput, gitRemoteInput;
  private TextView statusText, packageText;
  private CheckBox parkedCheck;
  private Switch visionSwitch;
  private Uri packageUri;
  private Session activeSession;
  private JSch activeJsch;
  private String activeHost, activeUser, activePassword, activePrivateKey;
  private int activePort;
  private String remoteHome;

  @Override
  public void onCreate(Bundle state) {
    super.onCreate(state);
    buildUi();
  }

  private void buildUi() {
    ScrollView scroll = new ScrollView(this);
    LinearLayout page = new LinearLayout(this);
    page.setOrientation(LinearLayout.VERTICAL);
    page.setPadding(dp(18), dp(18), dp(18), dp(32));
    scroll.addView(page);

    TextView title = text("智驾远程管理", 24, true);
    page.addView(title);
    page.addView(text("通过 SSH 管理 C3X：升级包上传、纵横向参数、Git SSH 注册。密码和私钥只保留在当前运行内存。", 14, false));

    section(page, "设备 SSH");
    hostInput = edit("设备 IP 或主机名", "192.168.143.170", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
    page.addView(hostInput);
    LinearLayout row = new LinearLayout(this);
    row.setOrientation(LinearLayout.HORIZONTAL);
    portInput = edit("端口", "22", InputType.TYPE_CLASS_NUMBER);
    userInput = edit("SSH 用户", "comma", InputType.TYPE_CLASS_TEXT);
    row.addView(portInput, weight());
    row.addView(userInput, weight());
    page.addView(row);
    passwordInput = edit("SSH 密码（不保存）", "", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
    page.addView(passwordInput);
    privateKeyInput = edit("可选：粘贴 SSH 私钥（不保存）", "", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_MULTI_LINE | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
    privateKeyInput.setMinLines(2);
    privateKeyInput.setGravity(Gravity.TOP | Gravity.START);
    page.addView(privateKeyInput);
    Button connect = button("连接并校验 SSH 主机指纹");
    page.addView(connect);
    connect.setOnClickListener(v -> connect());
    parkedCheck = new CheckBox(this);
    parkedCheck.setText("车辆已停稳并挂入 P 档");
    page.addView(parkedCheck);

    section(page, "纵向 / 弯道参数");
    page.addView(text("保存参数前需确认已驻车。候选固件会在允许范围内再次限幅。", 13, false));
    addSlider(page, "accelResponse", "跟车加速响应", 1.00, 1.25, 1.15, 0.01, "×");
    addSlider(page, "brakeResponse", "制动响应", 1.00, 1.15, 1.08, 0.01, "×");
    addSlider(page, "turnEntryLatAccel", "弯道提前减速阈值", 0.80, 1.60, 0.95, 0.05, " m/s²");
    addSlider(page, "turnEntryDecel", "弯道准备减速度", 0.40, 1.30, 1.00, 0.05, " m/s²");
    addSlider(page, "turnMaxLatAccel", "弯道目标横向加速度", 1.40, 2.20, 1.70, 0.05, " m/s²");
    visionSwitch = new Switch(this);
    visionSwitch.setText("视觉弯道预测控制");
    visionSwitch.setChecked(true);
    page.addView(visionSwitch);
    LinearLayout paramButtons = new LinearLayout(this);
    paramButtons.addView(button("读取设备参数"), weight());
    paramButtons.addView(button("保存参数"), weight());
    page.addView(paramButtons);
    ((Button) paramButtons.getChildAt(0)).setOnClickListener(v -> readParams());
    ((Button) paramButtons.getChildAt(1)).setOnClickListener(v -> saveParams());

    section(page, "固件升级");
    page.addView(text("选择 C3X 源码升级包。应用会上传、备份当前目录并切换版本；不会远程重启设备。完成后手动重启。", 13, false));
    Button choose = button("选择 .tar.gz 升级包");
    page.addView(choose);
    choose.setOnClickListener(v -> pickPackage());
    packageText = text("尚未选择升级包", 13, false);
    page.addView(packageText);
    Button upgrade = button("上传并安装到设备");
    page.addView(upgrade);
    upgrade.setOnClickListener(v -> upgradePackage());

    section(page, "Git SSH");
    page.addView(text("生成的公钥只显示在本机；请手动添加到 Git 托管账户后再拉取。设备源码包若没有 .git，拉取会克隆到 /data/zhpilot-git，不会覆盖正在运行的版本。", 13, false));
    gitRemoteInput = edit("Git SSH 仓库地址", "git@github.com:owner/repository.git", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
    page.addView(gitRemoteInput);
    LinearLayout gitButtons = new LinearLayout(this);
    Button register = button("生成 / 显示设备公钥");
    Button pull = button("Git 克隆 / Pull");
    gitButtons.addView(register, weight());
    gitButtons.addView(pull, weight());
    page.addView(gitButtons);
    register.setOnClickListener(v -> registerGitKey());
    pull.setOnClickListener(v -> gitPull());

    section(page, "状态");
    statusText = text("未连接", 14, false);
    statusText.setTextIsSelectable(true);
    page.addView(statusText);
    setContentView(scroll);
  }

  private void addSlider(LinearLayout parent, String key, String label, double min, double max,
                         double initial, double step, String suffix) {
    LinearLayout box = new LinearLayout(this);
    box.setOrientation(LinearLayout.VERTICAL);
    TextView valueText = text("", 14, false);
    SeekBar seek = new SeekBar(this);
    int maxProgress = (int) Math.round((max - min) / step);
    seek.setMax(maxProgress);
    seek.setProgress((int) Math.round((initial - min) / step));
    ParamSlider control = new ParamSlider(key, label, min, max, step, suffix, seek, valueText);
    sliders.put(key, control);
    values.put(key, initial);
    control.updateLabel();
    seek.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
      @Override public void onProgressChanged(SeekBar bar, int progress, boolean fromUser) {
        values.put(key, min + progress * step);
        control.updateLabel();
      }
      @Override public void onStartTrackingTouch(SeekBar bar) { }
      @Override public void onStopTrackingTouch(SeekBar bar) { }
    });
    box.addView(valueText);
    box.addView(seek);
    parent.addView(box);
  }

  private void connect() {
    if (activeSession != null) activeSession.disconnect();
    activeSession = null;
    String host = hostInput.getText().toString().trim();
    String user = userInput.getText().toString().trim();
    String password = passwordInput.getText().toString();
    String privateKey = privateKeyInput.getText().toString();
    int port;
    try { port = Integer.parseInt(portInput.getText().toString().trim()); }
    catch (Exception e) { showStatus("SSH 端口无效"); return; }
    if (host.isEmpty() || user.isEmpty() || port < 1 || port > 65535) {
      showStatus("请填写设备地址、SSH 用户和有效端口");
      return;
    }
    showStatus("正在连接并校验 SSH 主机指纹…");
    worker.execute(() -> probeHost(host, port, user, password, privateKey));
  }

  private void probeHost(String host, int port, String user, String password, String privateKey) {
    try {
      JSch jsch = new JSch();
      String knownHosts = getFilesDir().getAbsolutePath() + "/known_hosts";
      jsch.setKnownHosts(knownHosts);
      Session probe = jsch.getSession(user, host, port);
      probe.setConfig("PreferredAuthentications", "none");
      probe.setConfig("StrictHostKeyChecking", "no");
      try { probe.connect(8000); } catch (JSchException ignored) { }
      HostKey received = probe.getHostKey();
      probe.disconnect();
      if (received == null) throw new Exception("未能取得 SSH 主机公钥");
      String token = port == 22 ? host : "[" + host + "]:" + port;
      byte[] keyBytes = java.util.Base64.getDecoder().decode(received.getKey());
      int trustState = jsch.getHostKeyRepository().check(token, keyBytes);
      if (trustState == HostKeyRepository.CHANGED) throw new Exception("设备主机指纹已变化，拒绝连接。请核实设备并清除旧指纹后再试。");
      activeJsch = jsch;
      activeHost = host;
      activeUser = user;
      activePassword = password;
      activePrivateKey = privateKey;
      activePort = port;
      if (trustState == HostKeyRepository.NOT_INCLUDED) {
        String fingerprint = received.getFingerPrint(jsch);
        runOnUiThread(() -> new AlertDialog.Builder(this)
          .setTitle("确认首次连接的设备")
          .setMessage("SSH 主机指纹：\n" + fingerprint + "\n\n只在确认这是你的 C3X 后信任此指纹。")
          .setNegativeButton("取消", (d, w) -> showStatus("已取消连接"))
          .setPositiveButton("信任并连接", (d, w) -> worker.execute(() -> trustAndAuthenticate(jsch, received, token)))
          .show());
      } else {
        authenticate(jsch);
      }
    } catch (Exception e) {
      showStatus("SSH 连接失败：" + e.getMessage());
    }
  }

  private void trustAndAuthenticate(JSch jsch, HostKey hostKey, String token) {
    try {
      byte[] keyBytes = java.util.Base64.getDecoder().decode(hostKey.getKey());
      jsch.getHostKeyRepository().add(new HostKey(token, keyBytes), null);
      authenticate(jsch);
    } catch (Exception e) {
      showStatus("保存 SSH 指纹失败：" + e.getMessage());
    }
  }

  private void authenticate(JSch jsch) {
    try {
      Session s = jsch.getSession(activeUser, activeHost, activePort);
      s.setConfig("StrictHostKeyChecking", "yes");
      s.setConfig("PreferredAuthentications", "publickey,password,keyboard-interactive");
      if (!activePrivateKey.trim().isEmpty()) {
        jsch.addIdentity("phone-key", activePrivateKey.getBytes(StandardCharsets.UTF_8), null, null);
      }
      if (!activePassword.isEmpty()) s.setPassword(activePassword);
      s.connect(10000);
      activeSession = s;
      ChannelSftp sftp = (ChannelSftp) s.openChannel("sftp");
      sftp.connect(5000);
      remoteHome = sftp.pwd();
      sftp.disconnect();
      showStatus("已连接 " + activeUser + "@" + activeHost + ":" + activePort + "\nSSH 指纹已校验。可读取参数或上传升级包。");
    } catch (Exception e) {
      showStatus("SSH 身份验证失败：" + e.getMessage());
    }
  }

  private void readParams() {
    runRemoteAction("get", new JSONObject(), reply -> {
      try {
        JSONObject result = new JSONObject(reply);
        if (!result.optBoolean("ok")) throw new Exception(result.optString("error"));
        JSONObject deviceValues = result.getJSONObject("values");
        for (String key : sliders.keySet()) {
          if (deviceValues.has(key)) setSlider(key, deviceValues.getDouble(key));
        }
        visionSwitch.setChecked(deviceValues.optBoolean("smartCruiseVision", true));
        showStatus("参数已读取：\n" + deviceValues.toString(2));
      } catch (Exception e) { showStatus("读取参数失败：" + e.getMessage() + "\n" + reply); }
    });
  }

  private void saveParams() {
    if (!requireParked()) return;
    try {
      JSONObject payload = new JSONObject();
      JSONObject params = new JSONObject();
      for (Map.Entry<String, Double> e : values.entrySet()) params.put(e.getKey(), e.getValue());
      params.put("smartCruiseVision", visionSwitch.isChecked());
      payload.put("values", params);
      payload.put("parkConfirmed", true);
      runRemoteAction("set", payload, reply -> showStatus("设备回复：\n" + reply));
    } catch (Exception e) { showStatus("参数序列化失败：" + e.getMessage()); }
  }

  private void registerGitKey() {
    if (!requireParked()) return;
    JSONObject payload = new JSONObject();
    try { payload.put("parkConfirmed", true); }
    catch (Exception ignored) { }
    runRemoteAction("registerGitKey", payload, reply -> {
      try {
        JSONObject result = new JSONObject(reply);
        if (!result.optBoolean("ok")) throw new Exception(result.optString("error"));
        String key = result.getString("publicKey");
        new AlertDialog.Builder(this).setTitle("添加设备公钥到 Git 托管账户")
          .setMessage(key)
          .setNegativeButton("关闭", null)
          .setPositiveButton("复制公钥", (d, w) -> {
            ClipboardManager clipboard = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
            clipboard.setPrimaryClip(ClipData.newPlainText("zhpilot C3X Git SSH key", key));
            showStatus("公钥已复制。请在 Git 托管网站手动添加，然后执行克隆 / Pull。");
          }).show();
      } catch (Exception e) { showStatus("生成公钥失败：" + e.getMessage() + "\n" + reply); }
    });
  }

  private void gitPull() {
    if (!requireParked()) return;
    JSONObject payload = new JSONObject();
    try {
      payload.put("parkConfirmed", true);
      payload.put("remote", gitRemoteInput.getText().toString().trim());
    } catch (Exception ignored) { }
    runRemoteAction("gitPull", payload, reply -> showStatus("Git 操作结果：\n" + reply));
  }

  private void pickPackage() {
    Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT);
    intent.addCategory(Intent.CATEGORY_OPENABLE);
    intent.setType("*/*");
    startActivityForResult(intent, PICK_PACKAGE);
  }

  @Override
  protected void onActivityResult(int requestCode, int resultCode, Intent data) {
    super.onActivityResult(requestCode, resultCode, data);
    if (requestCode == PICK_PACKAGE && resultCode == RESULT_OK && data != null) {
      packageUri = data.getData();
      packageText.setText(packageUri == null ? "未选择文件" : packageUri.toString());
    }
  }

  private void upgradePackage() {
    if (!requireParked()) return;
    if (packageUri == null) { showStatus("请先选择 .tar.gz 升级包"); return; }
    if (!isConnected()) { showStatus("请先连接 C3X SSH"); return; }
    showStatus("正在上传升级包并准备切换版本，请保持手机和设备连接…");
    worker.execute(() -> {
      try {
        String archivePath = remoteHome + "/zhpilot-c3x-candidate.tar.gz";
        String scriptPath = remoteHome + "/zhpilot-phone-upgrade.sh";
        ChannelSftp sftp = openSftp();
        try (InputStream input = getContentResolver().openInputStream(packageUri)) {
          if (input == null) throw new Exception("无法读取所选升级包");
          sftp.put(input, archivePath);
        }
        try (InputStream script = getAssets().open("phone_upgrade.sh")) {
          sftp.put(script, scriptPath);
        }
        sftp.disconnect();
        String reply = exec("sudo -n bash " + shQuote(scriptPath) + " " + shQuote(archivePath), "");
        showStatus("升级包已处理：\n" + reply + "\n\n如需启动新版本，请按设备维护流程手动重启。未执行重启。 ");
      } catch (Exception e) { showStatus("升级失败：" + e.getMessage()); }
    });
  }

  private interface ReplyHandler { void accept(String reply); }

  private void runRemoteAction(String action, JSONObject payload, ReplyHandler handler) {
    if (!isConnected()) { showStatus("请先连接 C3X SSH"); return; }
    try { payload.put("action", action); }
    catch (Exception ignored) { }
    showStatus("正在通过 SSH 执行：" + action + "…");
    worker.execute(() -> {
      try {
        String scriptPath = remoteHome + "/zhpilot-phone-remote.py";
        ChannelSftp sftp = openSftp();
        try (InputStream script = getAssets().open("remote_control.py")) { sftp.put(script, scriptPath); }
        sftp.disconnect();
        String command = "sudo -n env OPENPILOT_PREFIX=zhpilot /data/zhpilot/.venv/bin/python " + shQuote(scriptPath);
        String reply = exec(command, payload.toString());
        runOnUiThread(() -> handler.accept(reply));
      } catch (Exception e) { showStatus("SSH 操作失败：" + e.getMessage()); }
    });
  }

  private ChannelSftp openSftp() throws Exception {
    if (!isConnected()) throw new Exception("SSH 会话已断开");
    Channel channel = activeSession.openChannel("sftp");
    channel.connect(5000);
    return (ChannelSftp) channel;
  }

  private String exec(String command, String stdin) throws Exception {
    if (!isConnected()) throw new Exception("SSH 会话已断开");
    ChannelExec channel = (ChannelExec) activeSession.openChannel("exec");
    ByteArrayOutputStream stdout = new ByteArrayOutputStream();
    ByteArrayOutputStream stderr = new ByteArrayOutputStream();
    channel.setCommand(command);
    channel.setInputStream(new ByteArrayInputStream(stdin.getBytes(StandardCharsets.UTF_8)));
    channel.setOutputStream(stdout);
    channel.setErrStream(stderr);
    channel.connect(5000);
    long deadline = System.currentTimeMillis() + 180000;
    while (!channel.isClosed() && System.currentTimeMillis() < deadline) Thread.sleep(100);
    if (!channel.isClosed()) { channel.disconnect(); throw new Exception("远程命令超时"); }
    int exit = channel.getExitStatus();
    channel.disconnect();
    String out = new String(stdout.toByteArray(), StandardCharsets.UTF_8);
    String err = new String(stderr.toByteArray(), StandardCharsets.UTF_8);
    if (exit != 0) throw new Exception("远程命令退出码 " + exit + ": " + (out + "\n" + err).trim());
    return out.trim();
  }

  private boolean requireParked() {
    if (parkedCheck != null && parkedCheck.isChecked()) return true;
    showStatus("请先确认车辆已停稳并挂入 P 档，再执行设备升级或参数/Git 修改。");
    return false;
  }

  private boolean isConnected() { return activeSession != null && activeSession.isConnected(); }

  private void setSlider(String key, double value) {
    ParamSlider control = sliders.get(key);
    if (control == null) return;
    double safe = Math.max(control.min, Math.min(control.max, value));
    values.put(key, safe);
    control.seek.setProgress((int) Math.round((safe - control.min) / control.step));
    control.updateLabel();
  }

  private String shQuote(String value) { return "'" + value.replace("'", "'\\''") + "'"; }

  private void showStatus(String text) {
    runOnUiThread(() -> { if (statusText != null) statusText.setText(text); });
  }

  private TextView text(String value, int size, boolean bold) {
    TextView view = new TextView(this);
    view.setText(value);
    view.setTextSize(size);
    if (bold) view.setTypeface(null, android.graphics.Typeface.BOLD);
    view.setPadding(0, dp(8), 0, dp(8));
    return view;
  }

  private EditText edit(String hint, String value, int inputType) {
    EditText field = new EditText(this);
    field.setSingleLine(inputType != (InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_MULTI_LINE | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS));
    field.setHint(hint);
    field.setText(value);
    field.setInputType(inputType);
    field.setTextSize(15);
    return field;
  }

  private Button button(String label) {
    Button b = new Button(this);
    b.setText(label);
    return b;
  }

  private void section(LinearLayout parent, String title) {
    TextView header = text(title, 18, true);
    header.setPadding(0, dp(18), 0, dp(4));
    parent.addView(header);
  }

  private LinearLayout.LayoutParams weight() {
    return new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f);
  }

  private int dp(int v) { return (int) (v * getResources().getDisplayMetrics().density + 0.5f); }

  @Override
  protected void onDestroy() {
    super.onDestroy();
    if (activeSession != null) activeSession.disconnect();
    worker.shutdownNow();
  }

  private static class ParamSlider {
    final String key, label, suffix;
    final double min, max, step;
    final SeekBar seek;
    final TextView valueText;
    ParamSlider(String key, String label, double min, double max, double step, String suffix,
                SeekBar seek, TextView valueText) {
      this.key = key; this.label = label; this.min = min; this.max = max; this.step = step;
      this.suffix = suffix; this.seek = seek; this.valueText = valueText;
    }
    void updateLabel() {
      double value = min + seek.getProgress() * step;
      valueText.setText(label + "：" + String.format(java.util.Locale.US, "%.2f", value) + suffix);
    }
  }
}
