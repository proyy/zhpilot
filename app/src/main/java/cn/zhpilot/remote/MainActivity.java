package cn.zhpilot.remote;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.os.SystemClock;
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

import com.jcraft.jsch.ChannelExec;
import com.jcraft.jsch.ChannelSftp;
import com.jcraft.jsch.HostKey;
import com.jcraft.jsch.HostKeyRepository;
import com.jcraft.jsch.JSch;
import com.jcraft.jsch.Session;

import org.json.JSONObject;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.File;
import java.security.DigestInputStream;
import java.security.MessageDigest;
import java.util.UUID;
import java.nio.charset.StandardCharsets;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class MainActivity extends Activity {
  private static final int PICK_PACKAGE = 42;
  private final ExecutorService worker = Executors.newSingleThreadExecutor();
  private final Map<String, ParamSlider> sliders = new LinkedHashMap<>();
  private final Map<String, Double> edited = new LinkedHashMap<>();

  private EditText hostInput, portInput, userInput, passwordInput, privateKeyInput, gitRemoteInput;
  private TextView statusText, packageText;
  private CheckBox parkedCheck;
  private Switch visionSwitch;
  private Uri packageUri;
  private volatile Session activeSession;
  private volatile int generation;
  private boolean applying, visionEdited, settingsBusy, visionWritable;
  private Button saveButton;
  private TextView paramNote;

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
    hostInput = edit("设备 IP 或主机名", getPreferences(MODE_PRIVATE).getString("host", ""), InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
    page.addView(hostInput);
    LinearLayout row = new LinearLayout(this);
    row.setOrientation(LinearLayout.HORIZONTAL);
    portInput = edit("端口", getPreferences(MODE_PRIVATE).getString("port", "22"), InputType.TYPE_CLASS_NUMBER);
    userInput = edit("SSH 用户", getPreferences(MODE_PRIVATE).getString("user", "comma"), InputType.TYPE_CLASS_TEXT);
    row.addView(portInput, weight());
    row.addView(userInput, weight());
    page.addView(row);
    passwordInput = edit("SSH 密码（不保存）", "", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
    page.addView(passwordInput);
    privateKeyInput = edit("可选：粘贴 SSH 私钥（不保存）", "", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_MULTI_LINE | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
    privateKeyInput.setMinLines(2);
    privateKeyInput.setGravity(Gravity.TOP | Gravity.START);
    privateKeyInput.setTransformationMethod(android.text.method.PasswordTransformationMethod.getInstance());
    privateKeyInput.setSaveEnabled(false);
    passwordInput.setSaveEnabled(false);
    page.addView(privateKeyInput);
    Button connect = button("连接并校验 SSH 主机指纹");
    page.addView(connect);
    connect.setOnClickListener(v -> connect());
    parkedCheck = new CheckBox(this);
    parkedCheck.setText("车辆已停稳并挂入 P 档");
    page.addView(parkedCheck);

    section(page, "纵向 / 弯道参数");
    paramNote = text("连接后读取设备支持的参数。", 13, false);
    page.addView(paramNote);
    addSlider(page, "accelResponse", "跟车加速响应", 1.00, 1.25, 1.15, 0.01, "×");
    addSlider(page, "brakeResponse", "制动响应", 1.00, 1.15, 1.08, 0.01, "×");
    addSlider(page, "turnEntryLatAccel", "弯道提前减速阈值", 0.80, 1.60, 0.95, 0.05, " m/s²");
    addSlider(page, "turnEntryDecel", "弯道准备减速度", 0.40, 1.30, 1.00, 0.05, " m/s²");
    addSlider(page, "turnMaxLatAccel", "弯道目标横向加速度", 1.40, 2.20, 1.70, 0.05, " m/s²");
    visionSwitch = new Switch(this);
    visionSwitch.setText("视觉弯道预测控制");
    visionSwitch.setOnCheckedChangeListener((view, checked) -> {
      if (!applying) { visionEdited = true; saveButton.setEnabled(true); }
    });
    page.addView(visionSwitch);
    LinearLayout paramButtons = new LinearLayout(this);
    paramButtons.addView(button("读取设备参数"), weight());
    saveButton = button("保存参数");
    paramButtons.addView(saveButton, weight());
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
    page.addView(text("生成的公钥只显示在本机；请手动添加到 Git 托管账户后再拉取。固件通过压缩包安装时，Git 下载到独立目录；完成后会显示实际路径。", 13, false));
    gitRemoteInput = edit("Git SSH 仓库地址", "git@github.com:proyy/zhpilot.git", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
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
    resetSettings();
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
    box.setVisibility(View.GONE);
    control.updateLabel();
    seek.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
      @Override public void onProgressChanged(SeekBar bar, int progress, boolean fromUser) {
        if (fromUser) {
          edited.put(key, Math.round((min + progress * step) * 100.0) / 100.0);
          saveButton.setEnabled(true);
        }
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
    String host = hostInput.getText().toString().trim();
    String user = userInput.getText().toString().trim();
    String password = passwordInput.getText().toString();
    String privateKey = privateKeyInput.getText().toString().trim();
    int port;
    try { port = Integer.parseInt(portInput.getText().toString().trim()); }
    catch (NumberFormatException e) { showStatus("SSH 端口无效"); return; }
    if (host.isEmpty() || user.isEmpty() || port < 1 || port > 65535) {
      showStatus("请填写设备地址、SSH 用户和有效端口"); return;
    }
    int attempt = ++generation;
    Session previous = activeSession;
    activeSession = null;
    if (previous != null) previous.disconnect();
    parkedCheck.setChecked(false);
    resetSettings();
    showStatus("正在校验 SSH 主机指纹…");
    File store = new File(getFilesDir(), "known_hosts");
    worker.execute(() -> {
      try {
        JSch client = SshTrust.load(store);
        HostKey key = SshTrust.probe(client, user, host, port);
        int trust = SshTrust.status(client, key);
        if (trust == HostKeyRepository.CHANGED) throw new Exception("设备主机指纹已变化，请核实设备");
        if (trust == HostKeyRepository.OK) {
          authenticate(attempt, client, host, port, user, password, privateKey);
        } else {
          runOnUiThread(() -> {
            if (generation != attempt) return;
            new AlertDialog.Builder(this).setTitle("确认首次连接的设备")
              .setMessage(user + "@" + host + ":" + port + "\nSSH 主机指纹：" + key.getFingerPrint(client))
              .setNegativeButton("取消", (dialog, which) -> showStatus("已取消连接"))
              .setPositiveButton("信任并连接", (dialog, which) -> worker.execute(() -> {
                if (generation != attempt) return;
                try {
                  authenticate(attempt, SshTrust.confirm(store, key), host, port, user, password, privateKey);
                } catch (Exception e) { showStatus(attempt, "连接失败：" + e.getMessage()); }
              })).show();
          });
        }
      } catch (Exception e) { showStatus(attempt, "SSH 连接失败：" + e.getMessage()); }
    });
  }

  private void authenticate(int attempt, JSch client, String host, int port, String user,
                            String password, String privateKey) throws Exception {
    if (generation != attempt) return;
    Session session = client.getSession(user, host, port);
    session.setConfig("StrictHostKeyChecking", "yes");
    session.setConfig("PreferredAuthentications", "publickey,password,keyboard-interactive");
    session.setServerAliveInterval(15000);
    if (!privateKey.isEmpty()) client.addIdentity("phone-key", privateKey.getBytes(StandardCharsets.UTF_8), null, null);
    if (!password.isEmpty()) session.setPassword(password);
    try {
      session.connect(12000);
    } catch (Exception e) {
      session.disconnect();
      throw e;
    }
    runOnUiThread(() -> {
      if (generation != attempt || isDestroyed()) { session.disconnect(); return; }
      activeSession = session;
      getPreferences(MODE_PRIVATE).edit().putString("host", host).putString("port", Integer.toString(port))
          .putString("user", user).apply();
      readParams();
    });
  }

  private void resetSettings() {
    applying = true;
    edited.clear();
    visionEdited = false;
    visionWritable = false;
    settingsBusy = false;
    for (ParamSlider slider : sliders.values()) ((View) slider.seek.getParent()).setVisibility(View.GONE);
    visionSwitch.setChecked(false);
    visionSwitch.setEnabled(false);
    saveButton.setEnabled(false);
    applying = false;
    paramNote.setText("连接后读取设备支持的参数。");
  }

  private void displaySettings(String reply) {
    try {
      JSONObject result = new JSONObject(reply);
      JSONObject data = result.getJSONObject("values");
      resetSettings();
      applying = true;
      int visible = 0;
      for (ParamSlider slider : sliders.values()) {
        if (!data.has(slider.key)) continue;
        ((View) slider.seek.getParent()).setVisibility(View.VISIBLE);
        setSlider(slider.key, data.getDouble(slider.key));
        visible++;
      }
      visionSwitch.setChecked(data.optBoolean("smartCruiseVision", false));
      visionWritable = result.getBoolean("visionAvailable");
      visionSwitch.setEnabled(visionWritable);
      String note = visible == 0 ? "当前固件使用内置的加速、制动和弯道标定。" : "已读取设备支持的调节项。";
      if (!visionWritable) note += " 视觉弯道开关需设备启用纵向控制或巡航按键管理。";
      paramNote.setText(note);
    } catch (Exception e) { throw new IllegalArgumentException("设备参数回复无效：" + e.getMessage(), e); }
    finally { applying = false; }
  }

  private void setSettingsBusy(boolean busy) {
    settingsBusy = busy;
    for (ParamSlider slider : sliders.values()) slider.seek.setEnabled(!busy);
    visionSwitch.setEnabled(!busy && visionWritable);
    saveButton.setEnabled(!busy && (!edited.isEmpty() || visionEdited));
  }

  private void readParams() {
    runRemoteAction("get", new JSONObject(), reply -> {
      displaySettings(reply);
      showStatus("已连接，设备参数已读取。");
    });
  }

  private void saveParams() {
    if (!requireParked()) return;
    try {
      JSONObject params = new JSONObject();
      for (Map.Entry<String, Double> entry : edited.entrySet()) params.put(entry.getKey(), entry.getValue());
      if (visionEdited && visionSwitch.isEnabled()) params.put("smartCruiseVision", visionSwitch.isChecked());
      if (params.length() == 0) return;
      JSONObject payload = new JSONObject().put("parkConfirmed", true).put("values", params);
      runRemoteAction("set", payload, reply -> {
        displaySettings(reply);
        showStatus("设备已保存并回读参数。");
      });
    } catch (Exception e) { showStatus("无法保存参数：" + e.getMessage()); }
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
    runRemoteAction("gitPull", payload, reply -> {
      try {
        JSONObject result = new JSONObject(reply);
        String path = result.getString("path");
        showStatus("源码目录 " + path + "\n" + (path.equals("/data/zhpilot") ? "运行目录已更新。" : "已下载到独立目录。") + "\n" + result.optString("output"));
      } catch (Exception e) { showStatus("Git 回复无效：" + e.getMessage()); }
    });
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
    Uri selected = packageUri;
    if (selected == null) { showStatus("请先选择 .tar.gz 升级包"); return; }
    Session session = activeSession;
    if (session == null || !session.isConnected()) { showStatus("请先连接 C3X SSH"); return; }
    int attempt = generation;
    showStatus("正在上传并核对所选升级包…");
    worker.execute(() -> {
      if (session != activeSession) return;
      ChannelSftp sftp = null;
      String directory = null;
      try {
        sftp = (ChannelSftp) session.openChannel("sftp");
        sftp.connect(15000);
        String upload = sftp.pwd() + "/.zhpilot-update-" + UUID.randomUUID();
        sftp.mkdir(upload);
        directory = upload;
        sftp.chmod(0700, directory);
        String archive = directory + "/source.tar.gz";
        MessageDigest sha = MessageDigest.getInstance("SHA-256");
        try (InputStream file = getContentResolver().openInputStream(selected)) {
          if (file == null) throw new Exception("无法读取所选升级包");
          try (DigestInputStream input = new DigestInputStream(file, sha)) { sftp.put(input, archive); }
        }
        StringBuilder hash = new StringBuilder();
        for (byte value : sha.digest()) hash.append(String.format(java.util.Locale.ROOT, "%02x", value & 0xff));
        showStatus(attempt, "上传完成，正在设备上校验、备份并安装…");
        String command = "sudo -n -- /usr/bin/python3.12 -I -c " + shQuote(asset("phone_upgrade.py"))
            + " " + shQuote(archive) + " " + hash;
        String reply = exec(session, command, asset("c3x_install_default.sh"), 30 * 60_000L);
        showStatus(attempt, reply + "\n请手动重启 C3X 以启用新版本。");
      } catch (Exception e) { showStatus(attempt, "升级未确认完成：" + e.getMessage()); }
      finally {
        if (sftp != null) {
          if (directory != null && sftp.isConnected()) {
            try { sftp.rm(directory + "/source.tar.gz"); } catch (Exception ignored) { }
            try { sftp.rmdir(directory); } catch (Exception ignored) { }
          }
          sftp.disconnect();
        }
      }
    });
  }

  private String asset(String name) throws Exception {
    try (InputStream input = getAssets().open(name); ByteArrayOutputStream data = new ByteArrayOutputStream()) {
      byte[] buffer = new byte[4096];
      int length;
      while ((length = input.read(buffer)) != -1) data.write(buffer, 0, length);
      return data.toString("UTF-8");
    }
  }

  private interface ReplyHandler { void accept(String reply); }

  private void runRemoteAction(String action, JSONObject payload, ReplyHandler handler) {
    Session session = activeSession;
    if (session == null || !session.isConnected()) { showStatus("请先连接 C3X SSH"); return; }
    int attempt = generation;
    boolean params = action.equals("get") || action.equals("set");
    if (params && settingsBusy) return;
    try { payload.put("action", action); }
    catch (Exception e) { showStatus(e.getMessage()); return; }
    if (params) setSettingsBusy(true);
    showStatus("设备正在处理 " + action + "…");
    worker.execute(() -> {
      if (session != activeSession) return;
      try {
        String runner = params
            ? "if [ \"$(id -un)\" = comma ]; then set --; else set -- sudo -n -u comma --; fi; "
              + "exec \"$@\" /data/zhpilot/.venv/bin/python -I -c "
            : "sudo -n -- /usr/bin/python3.12 -I -c ";
        String reply = exec(session, runner + shQuote(asset("remote_control.py")), payload.toString(), 4 * 60_000L);
        JSONObject response = new JSONObject(reply);
        if (!response.getBoolean("ok")) throw new Exception(response.optString("error"));
        runOnUiThread(() -> {
          if (generation != attempt || isDestroyed()) return;
          try { handler.accept(reply); }
          catch (Exception invalid) { showStatus("设备回复无效：" + invalid.getMessage()); }
        });
      } catch (Exception e) { showStatus(attempt, "SSH 操作失败：" + e.getMessage()); }
      finally {
        if (params) runOnUiThread(() -> { if (generation == attempt && !isDestroyed()) setSettingsBusy(false); });
      }
    });
  }

  private String exec(Session session, String command, String stdin, long timeout) throws Exception {
    ChannelExec channel = (ChannelExec) session.openChannel("exec");
    ByteArrayOutputStream stdout = new ByteArrayOutputStream();
    ByteArrayOutputStream stderr = new ByteArrayOutputStream();
    try {
      channel.setCommand(command);
      channel.setInputStream(new ByteArrayInputStream(stdin.getBytes(StandardCharsets.UTF_8)));
      channel.setOutputStream(stdout);
      channel.setErrStream(stderr);
      channel.connect(15000);
      long deadline = SystemClock.elapsedRealtime() + timeout;
      while (!channel.isClosed() && SystemClock.elapsedRealtime() < deadline) Thread.sleep(100);
      if (!channel.isClosed()) throw new Exception("等待设备回复超时");
      String out = stdout.toString("UTF-8").trim();
      if (channel.getExitStatus() != 0) {
        String detail = (out + "\n" + stderr.toString("UTF-8")).trim();
        try { detail = new JSONObject(out).getString("error"); } catch (Exception ignored) { }
        throw new Exception(detail.isEmpty() ? "SSH 通道中断或远程命令失败" : detail);
      }
      return out;
    } finally { channel.disconnect(); }
  }

  private boolean requireParked() {
    if (parkedCheck != null && parkedCheck.isChecked()) return true;
    showStatus("请先确认车辆已停稳并挂入 P 档，再执行设备升级或参数/Git 修改。");
    return false;
  }

  private void setSlider(String key, double value) {
    ParamSlider control = sliders.get(key);
    if (control == null) return;
    double safe = Math.max(control.min, Math.min(control.max, value));
    control.seek.setProgress((int) Math.round((safe - control.min) / control.step));
    control.updateLabel();
  }

  private String shQuote(String value) { return "'" + value.replace("'", "'\\''") + "'"; }

  private void showStatus(int attempt, String text) {
    runOnUiThread(() -> { if (generation == attempt && !isDestroyed()) statusText.setText(text); });
  }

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
    generation++;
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
