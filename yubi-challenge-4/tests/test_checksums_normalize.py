from voiceaudit.checksums import is_aadhaar, is_card_number, luhn_ok, verhoeff_check_digit, verhoeff_ok
from voiceaudit.normalize import scan_digits, spelled_sequences


def test_luhn_known_vectors():
    assert luhn_ok("4111111111111111") and luhn_ok("5500005555555559")
    assert not luhn_ok("4111111111111112")


def test_verhoeff_known_vectors():
    assert verhoeff_ok("2363") and not verhoeff_ok("2364")  # classic textbook vector
    for payload in ("23456789012", "98765432101"):
        assert verhoeff_ok(payload + verhoeff_check_digit(payload))


def test_card_and_aadhaar_shape_filters():
    assert is_card_number("4111111111111111")
    assert not is_card_number("0000000000000000")  # Luhn-valid but impossible IIN prefix
    p = "23456789012"
    assert is_aadhaar(p + verhoeff_check_digit(p))
    assert not is_aadhaar("1" + p[1:] + verhoeff_check_digit("1" + p[1:]))  # Aadhaar never starts with 0/1


def test_spoken_digits_and_fillers_form_one_run():
    sc = scan_digits("four one one one, uh, one one one one then 2222 3333")
    assert sc.runs == ("4111111122223333",) and sc.starts_with_run and sc.ends_with_run


def test_oh_never_starts_or_ends_a_run():
    assert scan_digits("oh i see").runs == ()
    assert scan_digits("oh one oh two oh").runs == ("102",)


def test_spelled_pan():
    assert spelled_sequences("it is a b c d e one two three four f ok") == ["ABCDE1234F"]
