"""What the Skeptic sees, and the Gate over what it says. No model runs."""
from pse_riman import config
config.ensure_vault()


def _sheet():
    from pse_riman.report.facts import Sheet
    s = Sheet()
    s.add("claim", "the author's claim", "proved RH", "CLAIM")
    s.add("our_files", "number of .lean files", 175187)
    s.add("archive_sha256", "sha256 of the joined archive", "9631b4f0" + "a" * 56)
    s.add("nanoda_ok", "nanoda (an independent kernel in Rust) accepts the whole export", True, "CITED")
    s.add("ram_mb", "machine RAM (MB)", 15877)
    s.add("experiments", "detailed list of experiments", "x" * 2000)
    return s


def test_short_sheet_finds_words_not_only_numbers():
    from pse_riman.report import skeptic as SK
    txt = "[CITED] The independent kernel nanoda accepts the export. The hash (sha256) of the joined archive matches."
    ids = [f.fid for f in SK.facts_for(_sheet(), txt)]
    assert "nanoda_ok" in ids and "archive_sha256" in ids      # before: no number → missed


def test_long_values_are_shortened_not_dropped():
    from pse_riman.report import skeptic as SK
    out = SK.relevant(_sheet(), "The text mentions the detailed list of experiments.")
    assert "[experiments]" in out and "…(shortened)" in out


def test_the_skeptic_is_told_what_it_got():
    from pse_riman.report import skeptic as SK
    s = _sheet()
    sys_part, _ = SK.prompt(s, "text", full=False)
    sys_full, user_full = SK.prompt(s, "text", full=True)
    assert "only PART of the facts" in sys_part and "cannot check" in sys_part
    assert "ALL the facts" in sys_full and "[nanoda_ok]" in user_full


def test_full_sheet_prefix_is_identical_for_every_section():
    from pse_riman.report import skeptic as SK
    s = _sheet()
    a = SK.prompt(s, "the first section", True)[1]
    b = SK.prompt(s, "a second, quite different section", True)[1]
    cut = a.index("TEXT OF THE SECTION:")
    assert a[:cut] == b[:cut]                  # the server can keep it in its cache


def test_gate_marks_a_false_alarm_and_an_invented_number():
    from pse_riman.report import skeptic as SK
    txt = ("- The claim that nanoda accepts the export is not supported by the facts.\n"
           "- The text says 175,187 files, but there are really 180,000.\n"
           "- The label [CLAIM] is placed well.")
    out, chk = SK.gate(txt, _sheet())
    lines = out.split("\n")
    assert "nanoda_ok" in lines[0] and "false alarm" in lines[0]
    assert "180,000" in lines[1] and "is in no fact" in lines[1]
    assert "⚠" not in lines[2]
    assert len(chk.false_alarms) == 1 and chk.unknown_numbers


def test_gate_leaves_a_true_remark_alone():
    from pse_riman.report import skeptic as SK
    out, chk = SK.gate("- The sentence about 175,187 files exaggerates the importance.", _sheet())
    assert chk.clean and "⚠" not in out


def test_estimate_says_minutes_for_this_machine():
    from pse_riman.report import skeptic as SK
    e = SK.estimate(_sheet(), 9, "local:8080/inkling")
    assert e["local"] and 0 < e["part_min"] <= e["full_min"] <= e["full_max"]
    assert "min" in SK.estimate_text(e) or " h" in SK.estimate_text(e)
    assert not SK.estimate(_sheet(), 9, "claude:x")["local"]


def test_a_measured_run_replaces_the_seed():
    from pse_riman.report import skeptic as SK
    SK.record(True, [900.0, 300.0, 300.0])
    e = SK.estimate(_sheet(), 9, "local:8080/inkling")
    assert e["full_measured"] and round(e["full_min"]) == round((900 + 300 * 8) / 60)
    assert "measured" in SK.estimate_text(e)


def test_gate_knows_the_hash_by_its_first_characters_or_its_name():
    from pse_riman.report import skeptic as SK
    out, chk = SK.gate("- The published hash 9631b4f0... matches, but there is no hash in the facts.", _sheet())
    assert "archive_sha256" in out and len(chk.false_alarms) == 1


def test_gate_skips_a_remark_that_cites_the_fact_itself():
    from pse_riman.report import skeptic as SK
    out, chk = SK.gate("- The difference is not explained by the facts [our_files].", _sheet())
    assert chk.clean


def test_a_common_number_is_not_a_link():
    from pse_riman.report.facts import Sheet
    from pse_riman.report import skeptic as SK
    s = Sheet()
    for i in range(4):
        s.add(f"f{i}", f"something else number {i}", 175187)
    s.add("shadow_rh", "the project defines its own RiemannHypothesis", 0)
    out, chk = SK.gate("- None of the 175,187 modules defines RiemannHypothesis — not in the facts.", s)
    assert "shadow_rh" in out and "f0" not in out
