"""Unit tests for recursive nested entity discovery and declarative forbidden_terms gate."""
from __future__ import annotations

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tavern_cli.cli import (
    _iter_entity_dirs,
    check_single_project,
    render_entities_and_branches_doc,
)


def _write_yaml(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


class NestedAndForbiddenTests(unittest.TestCase):
    def test_nested_entities_discovered_checked_and_docs_rendered(self) -> None:
        with TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "demo"
            _write_yaml(
                pdir / "project.yaml",
                "name: Demo\nnaming_style: strict_underscore\ndomains: [events]\n",
            )
            _write_yaml(
                pdir / "entities/events/canon/tv/s1/e01/base.yaml",
                (
                    "事件标识:\n"
                    "  名称: 第一话\n"
                    "  别名: [E01]\n"
                    "  所属阶段: y1\n"
                    "  时间锚点: s1e01\n"
                    "  详细度层级: detail\n"
                    "参与角色: []\n"
                    "发生地点: 公园\n"
                    "事件内容:\n"
                    "  宏观摘要: 摘要\n"
                    "  篇章因果: 因果\n"
                    "  现场细节: 细节\n"
                    "  事后状态变更: []\n"
                ),
            )
            _write_yaml(
                pdir / "branches/main.yaml",
                "description: 主线\nstack:\n  - base\n",
            )
            found = [eid for eid, _ in _iter_entity_dirs(pdir / "entities/events")]
            self.assertEqual(found, ["canon/tv/s1/e01"])

            errs, stats = check_single_project(pdir, ws=None, ws_root=Path(tmp), standalone=True)
            self.assertEqual(errs, [])
            self.assertEqual(stats["entities"], 1)
            self.assertEqual(stats["yamls"], 1)
            doc = render_entities_and_branches_doc(pdir)
            self.assertIn("`canon/tv/s1/e01`", doc)

    def test_forbidden_terms_blocks_entity_and_replace_string_but_allows_find_regex(self) -> None:
        with TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "demo"
            _write_yaml(
                pdir / "project.yaml",
                (
                    "name: Demo\n"
                    "naming_style: strict_underscore\n"
                    "domains: [mechanics]\n"
                    "forbidden_terms:\n"
                    "  - pattern: 茧\n"
                    "    reason: 全局禁用\n"
                    "  - regex: '硬痕|按痕'\n"
                    "    reason: 禁用替代词\n"
                ),
            )
            _write_yaml(
                pdir / "entities/mechanics/m1/base.yaml",
                (
                    "机制标识:\n"
                    "  名称: 测试\n"
                    "  别名: []\n"
                    "  作用域: demo\n"
                    "规则正文:\n"
                    "  核心原则: 指尖薄茧描写\n"
                    "  执行红线: []\n"
                    "  状态流转: ''\n"
                ),
            )
            _write_yaml(
                pdir / "entities/mechanics/m1/nsfw.yaml",
                "规则正文:\n  核心原则: 手茧\n",
            )
            (pdir / "src/regex").mkdir(parents=True, exist_ok=True)
            (pdir / "src/regex/ok.json").write_text(
                json.dumps([{"scriptName": "薄茧清理", "findRegex": "/薄茧/g", "replaceString": "细腻的指腹"}], ensure_ascii=False),
                encoding="utf-8",
            )
            (pdir / "src/regex/bad.json").write_text(
                json.dumps([{"scriptName": "坏规则", "findRegex": "/薄茧/g", "replaceString": "指尖硬痕"}], ensure_ascii=False),
                encoding="utf-8",
            )
            errs, _ = check_single_project(pdir, ws=None, ws_root=Path(tmp), standalone=True)
            joined = "\n".join(errs)
            self.assertIn("m1/base.yaml", joined)
            self.assertIn("m1/nsfw.yaml", joined)
            self.assertIn("src/regex/bad.json", joined)
            self.assertNotIn("src/regex/ok.json", joined)

    def test_forbidden_terms_malformed_fails_closed(self) -> None:
        with TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "demo"
            _write_yaml(
                pdir / "project.yaml",
                "name: Demo\nforbidden_terms:\n  - regex: '[unclosed'\n",
            )
            errs, _ = check_single_project(pdir, ws=None, ws_root=Path(tmp), standalone=True)
            self.assertTrue(any("Invalid forbidden_terms" in e for e in errs))

    def test_nsfw_branches_characters_and_negative_lookbehind(self) -> None:
        with TemporaryDirectory() as tmp:
            ws_root = Path(tmp)
            _write_yaml(ws_root / "workspace.yaml", "workspace: Demo\n")
            pdir = ws_root / "Lorebooks" / "DemoMod"
            _write_yaml(
                pdir / "project.yaml",
                (
                    "name: DemoMod\n"
                    "naming_style: strict_underscore\n"
                    "domains: [mechanics]\n"
                    "forbidden_names:\n"
                    "  - 朝月\n"
                    "forbidden_terms:\n"
                    "  - regex: '而非|(?<!拒)绝无'\n"
                    "    reason: 正向直写\n"
                    "  - regex: 'ManNipplePlay|后藤一里'\n"
                    "    reason: 跨仓零残留\n"
                ),
            )
            _write_yaml(
                pdir / "entities/mechanics/m1/base.yaml",
                (
                    "机制标识:\n"
                    "  名称: 放行测试\n"
                    "  别名: []\n"
                    "  作用域: DemoMod\n"
                    "规则正文:\n"
                    "  核心原则: 拒绝无脑数值膨胀\n"
                    "  执行红线: []\n"
                    "  状态流转: ''\n"
                ),
            )
            _write_yaml(
                pdir / "entities/mechanics/m1/nsfw.yaml",
                "规则正文:\n  核心原则: 朝月绝无退缩\n",
            )
            _write_yaml(
                pdir / "branches/main.yaml",
                "description: 保持平实而非套路\nstack:\n  - base\n",
            )
            _write_yaml(
                pdir / "branches/main-asatsuki.yaml",
                "description: 叠加朝月\nstack:\n  - base\n  - '@oc_asatsuki:base'\n",
            )
            _write_yaml(
                ws_root / "Characters" / "DemoMod" / "card.yaml",
                "greeting: 后藤一里出场\n",
            )
            errs, _ = check_single_project(pdir, ws=None, ws_root=ws_root, standalone=True)
            joined = "\n".join(errs)
            self.assertNotIn("m1/base.yaml", joined)
            self.assertIn("m1/nsfw.yaml", joined)
            self.assertIn("forbidden hardcoded name '朝月'", joined)
            self.assertIn("branches/main.yaml", joined)
            self.assertNotIn("branches/main-asatsuki.yaml", joined)
            self.assertIn("Characters/DemoMod/card.yaml", joined)

    def test_zero_dep_module_blocks_undeclared_peer_refs_and_slot_labels(self) -> None:
        from tavern_cli.workspace import load_workspace

        with TemporaryDirectory() as tmp:
            ws_root = Path(tmp)
            _write_yaml(
                ws_root / "workspace.yaml",
                (
                    "workspace: DemoWS\n"
                    "tool_root: " + str(Path(__file__).resolve().parent.parent) + "\n"
                    "assets_root: " + str(ws_root / "assets") + "\n"
                    "derived_root: " + str(ws_root / "derived") + "\n"
                    "nodes:\n"
                    "  - id: peer_work\n"
                    "    path: Lorebooks/PeerWork\n"
                    "    kind: work\n"
                    "    rating: sfw\n"
                    "  - id: standalone_mod\n"
                    "    path: Lorebooks/StandaloneMod\n"
                    "    kind: module\n"
                    "    rating: sfw\n"
                ),
            )
            peer_dir = ws_root / "Lorebooks" / "PeerWork"
            _write_yaml(
                peer_dir / "project.yaml",
                (
                    "name: PeerWork\n"
                    "naming_style: strict_underscore\n"
                    "domains: [mechanics]\n"
                    "slot_labels:\n"
                    "  characters.lead: 星野梦\n"
                    "  characters.protagonist: '{{user}}'\n"
                ),
            )
            _write_yaml(
                peer_dir / "entities/mechanics/p1/base.yaml",
                (
                    "机制标识:\n  名称: 占位\n  别名: []\n  作用域: PeerWork\n"
                    "规则正文:\n  核心原则: 占位\n  执行红线: []\n  状态流转: ''\n"
                ),
            )
            mod_dir = ws_root / "Lorebooks" / "StandaloneMod"
            _write_yaml(
                mod_dir / "project.yaml",
                "name: StandaloneMod\nnaming_style: strict_underscore\ndomains: [mechanics]\n",
            )
            _write_yaml(
                mod_dir / "entities/mechanics/m1/base.yaml",
                (
                    "机制标识:\n  名称: 独立测试\n  别名: []\n  作用域: StandaloneMod\n"
                    "规则正文:\n  核心原则: 提及星野梦与PeerWork\n  执行红线: []\n  状态流转: ''\n"
                ),
            )
            _write_yaml(
                mod_dir / "branches/main.yaml",
                "description: 非法跨节点引用\nstack:\n  - base\n  - '@peer_work:base'\n",
            )
            ws = load_workspace(ws_root)
            errs, _ = check_single_project(mod_dir, ws=ws, ws_root=ws_root, standalone=False)
            joined = "\n".join(errs)
            self.assertIn("zero-dependency node must not declare cross-node refs", joined)
            self.assertIn("undeclared peer reference '星野梦' (node:peer_work:slot_label)", joined)
            self.assertIn("undeclared peer reference 'PeerWork' (node:peer_work:name)", joined)


if __name__ == "__main__":
    unittest.main()
