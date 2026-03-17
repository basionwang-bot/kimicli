# Kimi Bridge Demo

一个让「网页端」通过中继服务调用**本地 Kimi Code / Kimi CLI** 的小工具，支持流式对话。

典型场景：

- 网站部署在阿里云
- 你的电脑本地运行 Kimi CLI（`kimi`）
- 网页端用户在页面上输入问题，实际由你本地的 Kimi 处理并流式返回

---

## 目录结构

- `relay/`：中继服务（FastAPI + WebSocket），部署在阿里云或本地
- `bridge/`：本地 Bridge 程序，连接中继并调用 `kimi --wire`

---

## 前置要求

- Python 3.10+
- 已安装并可在终端执行的 Kimi CLI（命令为 `kimi`）
- 已完成 `kimi login`，保证本地可以正常使用 Kimi

---

## 本地快速体验（推荐先在本机全部跑通）

### 1. 启动中继服务（relay）

```bash
cd relay
pip install -r requirements.txt
python main.py
# 或: uvicorn main:app --host 0.0.0.0 --port 8000
```

浏览器访问 `http://localhost:8000`，应能看到「Kimi Bridge 流式对话测试」页面。

### 2. 启动 Bridge（本地 Kimi 连接）

新开一个终端窗口：

```bash
cd bridge
pip install -r requirements.txt
python main.py --relay ws://localhost:8000/ws/bridge
```

终端会打印类似：

```text
设备码: a1b2c3d4
在测试页面输入此设备码以连接
```

### 3. 在测试页面验证流式对话

1. 打开 `http://localhost:8000`
2. 在「设备码」输入框中填入上一步终端输出的设备码（如 `a1b2c3d4`）
3. 点击「连接」
4. 在「消息」文本框输入内容（例如：`你好`），点击「发送」
5. 下方「输出（流式）」区域应逐字显示 Kimi 的回复

---

## 部署到阿里云（relay 长期运行）

1. 将 `relay/` 目录拷贝到阿里云 ECS，如 `/opt/kimicli/relay`
2. 在 ECS 上安装依赖并启动：

   ```bash
   cd /opt/kimicli/relay
   pip3 install -r requirements.txt
   # 前台测试
   python3 main.py
   # 或后台运行（简单版）
   nohup python3 main.py > relay.log 2>&1 &
   ```

3. 在阿里云安全组中放通 8000 端口（或通过 Nginx 反向代理）
4. 本地 Bridge 启动时指定公网地址：

   ```bash
   cd bridge
   python3 main.py --relay ws://你的ECS公网IP:8000/ws/bridge
   # 使用域名 + HTTPS 时可以改为：
   # python3 main.py --relay wss://你的域名/ws/bridge
   ```

5. 浏览器访问 `http://你的ECS公网IP:8000`（或 `https://你的域名`），输入设备码即可通过云端中继调用你本地的 Kimi

---

## Bridge 启动参数

| 参数           | 默认值                              | 说明                         |
|----------------|-------------------------------------|------------------------------|
| `--relay`      | `ws://localhost:8000/ws/bridge`     | 中继 WebSocket 地址          |
| `--device-code`| 自动生成                            | 设备码，不填则随机生成并打印 |

典型示例：

```bash
# 本地全链路测试
python3 main.py --relay ws://localhost:8000/ws/bridge

# 连接阿里云上的中继（使用 HTTPS 域名）
python3 main.py --relay wss://your-domain.com/ws/bridge
```

---

## 一键启动建议（本地）

在 macOS 上可以创建一个简单的 `.command` 脚本，例如：

```bash
#!/bin/bash
cd /Volumes/miaomiao/agentpaly/kimicli/bridge
python3 main.py --relay wss://your-domain.com/ws/bridge
```

赋予执行权限后（`chmod +x start_kimi_bridge.command`），双击该文件即可在终端自动启动 Bridge，方便日常使用。

