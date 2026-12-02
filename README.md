# MCW 脑电监测与分析平台

通过 LSL 接收实时脑电信号，在浏览器里查看波形，也可以上传历史 CSV 数据进行离线分析。

| 目录 | 用途 |
| --- | --- |
| [lsl_EEG](lsl_EEG/README.md) | 当前的实时监测、离线检测、数据分析与管理平台 |
| [eeg-dashboard](eeg-dashboard/README.md) | 早期 OpenBCI Cyton + Daisy 串口采集与展示 |

## 快速启动（Windows PowerShell）

在仓库根目录运行：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r lsl_EEG\requirements.txt
cd lsl_EEG
..\.venv\Scripts\python.exe run_dev.py
```

打开 [本地登录页](http://127.0.0.1:8081/login)。首次登录和管理员配置见 [用户与权限管理](lsl_EEG/README.md#用户与权限管理)。实时采集需要设备软件发布 LSL EEG 流，离线分析可直接使用已录制的 CSV。

## 当前实时监测

- 默认显示 `C4、O1、O2、Oz`，勾选其他通道后，所有可见波形会均分显示区域。
- 默认纵轴范围为 ±500 µV。显示滤波默认启用 0.3 Hz 高通、60 Hz 低通和 50 Hz 陷波，可分别调整。
- 后端提供可切换的 `db2` 小波重构，默认关闭。启用后保留 `A11 + D11 + … + D5`，用于对照观察。

平台配置、离线接口和测试命令见 [LSL 使用说明](lsl_EEG/README.md)。
