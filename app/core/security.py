"""密码哈希与安全相关工具。

**为什么用 Argon2id，而不是 MD5/SHA256/bcrypt？**

* MD5/SHA256 是"快"哈希，GPU 每秒能算几十亿次 → 泄露的哈希库用字典/暴力几小时就还原。
* 密码哈希必须"慢"，而且慢得可调。Argon2id 是当前 OWASP 推荐方案，同时抗 GPU 和
  抗侧信道攻击（id 混合模式）。
* 每个哈希自带随机 salt（`$argon2id$...$salt$hash`），所以**相同密码两次哈希结果不同** ——
  这让"撞库者用彩虹表批量比对"失效。

**为什么不用 passlib？**
passlib 长期缺乏维护，且与 bcrypt 4.x 有兼容性问题。`pwdlib` 是它的现代替代品，
API 更简单（hash / verify 两个方法），也是 FastAPI 官方文档现在的推荐。

**重要安全约定**：本文件是"密码"的唯一入口。任何地方都不得自己拼接 salt、
不得把明文密码写进日志、不得把 `password_hash` 放进响应模型。
"""

from __future__ import annotations

from pwdlib import PasswordHash

# recommended() 默认就是 Argon2id，且参数按 OWASP 建议配置。
# 放在模块级只初始化一次：它内部会解析配置，每次构造都有开销。
_password_hash = PasswordHash.recommended()


def hash_password(raw_password: str) -> str:
    """把明文密码哈希成可入库的字符串（形如 `$argon2id$v=19$m=65536,t=3,p=4$...`）。"""
    return _password_hash.hash(raw_password)


def verify_password(raw_password: str, password_hash: str) -> bool:
    """校验密码。

    `verify` 内部用**恒定时间比较**，不会因为"前几位对上了"而提前返回，
    从而避免攻击者通过响应时间逐字符猜出正确哈希。

    返回 bool 而不是抛异常：调用方（登录接口）需要把"密码错"与"用户不存在"
    处理成完全一致的响应（防用户枚举）。catch Exception 是为了防御数据库里
    存了损坏/空哈希的情况 —— 校验失败永远不该导致 500。
    """
    try:
        return _password_hash.verify(raw_password, password_hash)
    except Exception:  # noqa: BLE001 - 损坏的哈希视为校验失败，而不是把异常抛给用户
        return False
