#!/usr/bin/env python
"""生成 JWT RS256 签名密钥对（P0 建骨架，P2 才真正用上）。

为什么是 RSA + 每把密钥一个 `kid`（key id）？
    * 私钥只留在认证中心，用来签发；公钥通过 /.well-known/jwks.json 公开给所有业务服务验签。
      公钥泄露不影响安全（拿公钥伪造不了签名），这是 RS256 优于 HS256 的根本原因。
    * `kid` 写进 JWT header，验签方据此在公钥集合里挑对应的那把钥匙。
      没有 kid 就没法做密钥轮换：换钥匙后旧令牌会被判"签名不匹配"。
    * 轮换期间同时存在 active（新私钥签发）+ previous（旧公钥继续验签），实现零停机换钥。

用法：
    uv run python scripts/keygen.py                        # 生成 k-20261202
    uv run python scripts/keygen.py --kid k-2027-01 --force

产出的文件（已在 .gitignore 中排除，**绝对不能提交**）：
    secrets/keys/<kid>.pem        私钥（PKCS#8，权限 0600）
    secrets/keys/<kid>.pub.pem    公钥
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

# 允许脚本直接 `python scripts/keygen.py` 运行时找到项目根目录
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_KEY_DIR = PROJECT_ROOT / "secrets" / "keys"


def generate(key_dir: Path, kid: str, bits: int, force: bool) -> tuple[Path, Path]:
    """生成一对密钥并写盘，返回 (私钥路径, 公钥路径)。"""
    private_path = key_dir / f"{kid}.pem"
    public_path = key_dir / f"{kid}.pub.pem"

    # 幂等保护：默认不覆盖已有密钥。误覆盖会让线上所有令牌立刻失效（事故级操作）。
    if not force and (private_path.exists() or public_path.exists()):
        raise SystemExit(
            f"❌ 密钥已存在：{private_path}（如确需轮换，请用 --kid 指定新名字；"
            f"确需覆盖请加 --force）"
        )

    key_dir.mkdir(parents=True, exist_ok=True)

    # 2048 位够用且签验都更快；高安全场景用 3072/4096（验签会慢约 2-4 倍）
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=bits)

    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,  # PKCS#8 是现代通用格式
        encryption_algorithm=serialization.NoEncryption(),  # 文件权限 0600 兜底
    )
    public_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,  # 公钥标准格式
    )

    private_path.write_bytes(private_pem)
    public_path.write_bytes(public_pem)
    # 私钥权限收紧为 0600（仅属主可读写），避免同机其他用户读到
    os.chmod(private_path, 0o600)
    os.chmod(public_path, 0o644)

    return private_path, public_path


def main() -> int:
    parser = argparse.ArgumentParser(description="生成 JWT RS256 签名密钥对")
    parser.add_argument("--kid", default=None, help="密钥 ID，默认按日期生成，如 k-20261202")
    parser.add_argument("--bits", type=int, default=2048, help="RSA 位数，最低 2048")
    parser.add_argument("--dir", default=str(DEFAULT_KEY_DIR), help="输出目录")
    parser.add_argument("--force", action="store_true", help="允许覆盖同名密钥（危险）")
    args = parser.parse_args()

    if args.bits < 2048:
        raise SystemExit("❌ RSA 位数不能小于 2048（低于此强度主流库会拒绝使用）")

    kid = args.kid or f"k-{datetime.now(UTC):%Y%m%d}"
    key_dir = Path(args.dir)

    private_path, public_path = generate(key_dir, kid, args.bits, args.force)
    print(f"✅ 已生成密钥对（kid={kid}, {args.bits} bit）")
    print(f"   私钥：{private_path}  （已设为 0600，切勿提交到 git）")
    print(f"   公钥：{public_path}")
    print("\n下一步：在 .env 里设置")
    print(f"   JWT_ACTIVE_KID={kid}")
    print(f"   JWT_KEY_DIR={key_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
