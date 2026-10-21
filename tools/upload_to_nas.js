/**
 * 通过 ssh2 的 SFTP 上传本地文件到 NAS（ssh_upload 工具不可用时的备用通道）。
 *
 * 凭据与 ssh2 依赖均复用本机 ssh-manager 扩展，无需额外安装。
 * 在 Git Bash 下运行需加 MSYS_NO_PATHCONV=1，否则远端路径会被转换成 Windows 路径。
 *
 * 用法:
 *   MSYS_NO_PATHCONV=1 node tools/upload_to_nas.js <本地> <远端> [<本地2> <远端2> ...]
 */

const fs = require("fs");
const path = require("path");

const SSH_MANAGER = path.join(
  process.env.USERPROFILE || process.env.HOME,
  ".pi",
  "agent",
  "extensions",
  "ssh-manager"
);

const { Client } = require(path.join(SSH_MANAGER, "node_modules", "ssh2"));

/**
 * 读取 ssh-manager 里保存的服务器凭据。
 *
 * @param {string} name 服务器名称。
 * @returns {{host:string,port:number,username:string,password:string}} 连接参数。
 */
function loadServer(name) {
  const raw = fs.readFileSync(path.join(SSH_MANAGER, "servers.json"), "utf8");
  const data = JSON.parse(raw);
  const list = Array.isArray(data) ? data : data.servers || [];
  const found = list.find((item) => item.name === name);
  if (!found) {
    throw new Error("未找到服务器: " + name);
  }
  return {
    host: found.host,
    port: found.port,
    username: found.username,
    password: found.auth && found.auth.password,
  };
}

/**
 * 上传一批文件。
 *
 * @param {string} serverName 服务器名称。
 * @param {Array<[string,string]>} pairs 本地路径与远端路径对。
 * @returns {Promise<void>} 全部上传完成。
 */
function upload(serverName, pairs) {
  const cfg = loadServer(serverName);
  return new Promise((resolve, reject) => {
    const conn = new Client();
    conn
      .on("ready", () => {
        conn.sftp((err, sftp) => {
          if (err) {
            conn.end();
            reject(err);
            return;
          }
          let index = 0;
          const next = () => {
            if (index >= pairs.length) {
              conn.end();
              resolve();
              return;
            }
            const [local, remote] = pairs[index];
            index += 1;
            sftp.fastPut(local, remote, (putErr) => {
              if (putErr) {
                conn.end();
                putErr.message =
                  "上传 " + local + " -> " + remote + " 失败: " + putErr.message;
                reject(putErr);
                return;
              }
              const size = fs.statSync(local).size;
              console.log("[完成] " + local + " -> " + remote + " (" + size + " 字节)");
              next();
            });
          };
          next();
        });
      })
      .on("error", (err) => {
        err.message = "连接 " + cfg.username + "@" + cfg.host + ":" + cfg.port + " 失败: " + err.message;
        reject(err);
      })
      .connect(Object.assign({ readyTimeout: 15000, keepaliveInterval: 30000 }, cfg));
  });
}

const args = process.argv.slice(2);
if (args.length < 2 || args.length % 2 !== 0) {
  console.error("用法: node upload_nas.js <本地> <远端> [<本地> <远端> ...]");
  process.exit(2);
}

const pairs = [];
for (let i = 0; i < args.length; i += 2) {
  pairs.push([args[i], args[i + 1]]);
}

upload("SSY的NAS", pairs)
  .then(() => {
    console.log("[成功] 共上传 " + pairs.length + " 个文件");
  })
  .catch((err) => {
    console.error("[失败] " + err.message);
    process.exit(1);
  });
