//! Tray image from a PNG data URL (`data:image/png;base64,...`). No Tauri types.

fn value(c: u8) -> Option<u8> {
    match c {
        b'A'..=b'Z' => Some(c - b'A'),
        b'a'..=b'z' => Some(c - b'a' + 26),
        b'0'..=b'9' => Some(c - b'0' + 52),
        b'+' => Some(62),
        b'/' => Some(63),
        _ => None,
    }
}

fn base64_decode(text: &str) -> Result<Vec<u8>, String> {
    let digits: Vec<u8> = text.bytes().filter(|c| *c != b'=' && !c.is_ascii_whitespace()).collect();
    let mut out = Vec::with_capacity(digits.len() * 3 / 4);
    for chunk in digits.chunks(4) {
        if chunk.len() == 1 {
            return Err("truncated base64".into());
        }
        let mut acc = 0u32;
        for (i, c) in chunk.iter().enumerate() {
            acc |= (value(*c).ok_or("invalid base64 character")? as u32) << (18 - 6 * i);
        }
        out.extend_from_slice(&acc.to_be_bytes()[1..chunk.len()]);
    }
    Ok(out)
}

const PREFIX: &str = "data:image/png;base64,";

pub fn png_from_data_url(url: &str) -> Result<Vec<u8>, String> {
    let body = url.strip_prefix(PREFIX).ok_or("icon must be a PNG data URL")?;
    let bytes = base64_decode(body)?;
    if !bytes.starts_with(&[0x89, b'P', b'N', b'G']) {
        return Err("icon is not a PNG".into());
    }
    Ok(bytes)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn decodes_with_and_without_padding() {
        assert_eq!(base64_decode("TWFu").unwrap(), b"Man");
        assert_eq!(base64_decode("TWE=").unwrap(), b"Ma");
        assert_eq!(base64_decode("TQ==").unwrap(), b"M");
        assert_eq!(base64_decode("TQ").unwrap(), b"M");
        assert_eq!(base64_decode("+/8=").unwrap(), [0xfb, 0xff]);
    }

    #[test]
    fn rejects_garbage() {
        assert!(base64_decode("T*Fu").is_err());
        assert!(base64_decode("T").is_err());
    }

    #[test]
    fn accepts_only_png_data_urls() {
        // "iVBORw" is how every PNG starts in base64.
        assert_eq!(png_from_data_url("data:image/png;base64,iVBORw==").unwrap(), [0x89, 0x50, 0x4e, 0x47]);
        assert!(png_from_data_url("data:image/jpeg;base64,iVBORw==").is_err());
        assert!(png_from_data_url("data:image/png;base64,TWFu").is_err());
        assert!(png_from_data_url("iVBORw==").is_err());
    }
}
