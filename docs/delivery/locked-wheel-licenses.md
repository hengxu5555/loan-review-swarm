# 七项 Python 依赖许可证复核

依据本地项目 THIRD_PARTY.md 中待核的七条记录和 uv.lock 锁定版本逐项检查。每项从 PyPI 的文件分发站点读取一个锁定版本的 wheel，核对 SHA-256 后检查发行元数据及所附许可文件目录，并查阅对应版本的 PyPI 发布页。七份样本的摘要均与锁文件一致，未安装或执行依赖。

| 官方发布页 | 发布者声明 | 复核说明 |
| --- | --- | --- |
| [colorama 0.4.6](https://pypi.org/project/colorama/0.4.6/) | BSD License | PyPI 分类为 BSD，发行包带 LICENSE.txt，保留官方分类不推断精确标识。 |
| [jeepney 0.9.0](https://pypi.org/project/jeepney/0.9.0/) | MIT | 发行元数据声明 MIT，并附 LICENSE。 |
| [pywin32 312](https://pypi.org/project/pywin32/312/) | PSF | 发行元数据主声明为 PSF。包含 adodbapi、Pythonwin、Scintilla、IDLE 等组件的单独许可文件，应一并保留和核对。 |
| [pywin32-ctypes 0.2.3](https://pypi.org/project/pywin32-ctypes/0.2.3/) | BSD-3-Clause | 发行元数据声明 BSD-3-Clause，并附 LICENSE.txt。 |
| [secretstorage 3.5.0](https://pypi.org/project/secretstorage/3.5.0/) | BSD-3-Clause | 发行元数据声明 BSD-3-Clause，并附 LICENSE。 |
| [soupsieve 2.10](https://pypi.org/project/soupsieve/2.10/) | MIT | 仅核对清单中的 2.10 版本，发行包附 LICENSE.md。 |
| [win32-setctime 1.2.0](https://pypi.org/project/win32-setctime/1.2.0/) | MIT | 发行元数据声明 MIT，并附 LICENSE。 |

## 样本与校验值

| PyPI 原始发行包 | SHA-256 |
| --- | --- |
| [colorama-0.4.6-py2.py3-none-any.whl](https://files.pythonhosted.org/packages/d1/d6/3965ed04c63042e047cb6a3e6ed1a63a35087b6a609aa3a15ed8ac56c221/colorama-0.4.6-py2.py3-none-any.whl) | 4f1d9991f5acc0ca119f9d443620b77f9d6b33703e51011c16baf57afb285fc6 |
| [jeepney-0.9.0-py3-none-any.whl](https://files.pythonhosted.org/packages/b2/a3/e137168c9c44d18eff0376253da9f1e9234d0239e0ee230d2fee6cea8e55/jeepney-0.9.0-py3-none-any.whl) | 97e5714520c16fc0a45695e5365a2e11b81ea79bba796e26f9f1d178cb182683 |
| [pywin32-312-cp311-cp311-win32.whl](https://files.pythonhosted.org/packages/1f/f5/10a6e845a00fc5e7afd0a988b744f403d4d57162a28d160a093c4d9322f0/pywin32-312-cp311-cp311-win32.whl) | 17948aeadbdb091f0ced6ef0841620794e68327b94ee415571c1203594b7215c |
| [pywin32&#95;ctypes-0.2.3-py3-none-any.whl](https://files.pythonhosted.org/packages/de/3d/8161f7711c017e01ac9f008dfddd9410dff3674334c233bde66e7ba65bbf/pywin32_ctypes-0.2.3-py3-none-any.whl) | 8a1513379d709975552d202d942d9837758905c8d01eb82b8bcc30918929e7b8 |
| [secretstorage-3.5.0-py3-none-any.whl](https://files.pythonhosted.org/packages/b7/46/f5af3402b579fd5e11573ce652019a67074317e18c1935cc0b4ba9b35552/secretstorage-3.5.0-py3-none-any.whl) | 0ce65888c0725fcb2c5bc0fdb8e5438eece02c523557ea40ce0703c266248137 |
| [soupsieve-2.10-py3-none-any.whl](https://files.pythonhosted.org/packages/66/87/5ed59e1d0290564e2027ed066c52b059892c4637741337fc0967183c8d4d/soupsieve-2.10-py3-none-any.whl) | 8596eb8967d744174820280fa62b4542a2e955bfaccca73ed8a13c6eb8e9b502 |
| [win32&#95;setctime-1.2.0-py3-none-any.whl](https://files.pythonhosted.org/packages/e1/07/c6fe3ad3e685340704d314d765b7912993bcb8dc198f0e7a89382d37974b/win32_setctime-1.2.0-py3-none-any.whl) | 95d644c4e708aba81dc3704a116d8cbc974d70b3bdb8be1d150e36be6e9d1390 |

## 适用范围

本次仅复核上述版本的发行者声明及各一份样本。pywin32 取 Windows 32 位 CPython 3.11 构建，其他平台构建未逐一检查。实际再分发前，应以所选构建的完整授权文件为准，尤其应核对 pywin32 的内含组件。本记录不涉及项目权属或法律合规认定。未修改项目内的依赖清单。
