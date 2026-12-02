package cn.zhpilot.remote;

import com.jcraft.jsch.HostKey;
import com.jcraft.jsch.HostKeyRepository;
import com.jcraft.jsch.JSch;
import com.jcraft.jsch.JSchException;
import com.jcraft.jsch.Session;
import java.io.File;
import java.io.IOException;
import java.util.Base64;

final class SshTrust {
  static JSch load(File file) throws IOException, JSchException {
    if (!file.isFile() && !file.createNewFile()) throw new IOException("无法创建设备指纹文件");
    JSch client = new JSch();
    client.setKnownHosts(file.getAbsolutePath());
    return client;
  }

  static HostKey probe(JSch client, String user, String host, int port) throws JSchException {
    Session session = client.getSession(user, host, port);
    session.setConfig("StrictHostKeyChecking", "yes");
    session.setConfig("PreferredAuthentications", "none");
    try {
      session.connect(10000);
    } catch (JSchException failure) {
      if (session.getHostKey() == null) throw failure;
    } finally {
      session.disconnect();
    }
    return session.getHostKey();
  }

  static int status(JSch client, HostKey key) {
    HostKeyRepository known = client.getHostKeyRepository();
    int state = known.check(key.getHost(), Base64.getDecoder().decode(key.getKey()));
    if (state == HostKeyRepository.NOT_INCLUDED && known.getHostKey(key.getHost(), null).length > 0) {
      return HostKeyRepository.CHANGED;
    }
    return state;
  }

  static JSch confirm(File file, HostKey key) throws IOException, JSchException {
    JSch client = load(file);
    int state = status(client, key);
    if (state == HostKeyRepository.CHANGED) throw new JSchException("设备指纹已变化");
    if (state == HostKeyRepository.NOT_INCLUDED) client.getHostKeyRepository().add(key, null);
    client = load(file);
    if (status(client, key) != HostKeyRepository.OK) throw new IOException("设备指纹保存失败");
    return client;
  }
}
