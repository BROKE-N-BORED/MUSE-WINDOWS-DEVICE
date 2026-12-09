using System.Security.Cryptography;
using System.Text;

namespace MuseGadget.Core;

/// <summary>Base64url + hand-rolled HKDF-SHA256 (extract/expand), matching
/// the Python port byte-for-byte. HKDF is implemented with HMACSHA256
/// because .NET's HKDF.DeriveKey always runs extract+expand; the pairing
/// protocol also needs expand-only (session key -&gt; direction keys).</summary>
public static class Crypto
{
    public static string B64UrlEncode(ReadOnlySpan<byte> data) =>
        Convert.ToBase64String(data).Replace('+', '-').Replace('/', '_').TrimEnd('=');

    public static byte[] B64UrlDecode(string text, int maxChars = 4096)
    {
        if (string.IsNullOrEmpty(text) || text.Length > maxChars || text.Length % 4 == 1)
            throw new FormatException("invalid base64url length");
        foreach (var c in text)
            if (!(char.IsAsciiLetterOrDigit(c) || c is '-' or '_'))
                throw new FormatException("invalid base64url");
        var s = text.Replace('-', '+').Replace('_', '/');
        s += new string('=', (4 - s.Length % 4) % 4);
        return Convert.FromBase64String(s);
    }

    public static byte[] HkdfExtract(byte[]? salt, byte[] ikm)
    {
        salt ??= new byte[32];
        using var h = new HMACSHA256(salt);
        return h.ComputeHash(ikm);
    }

    public static byte[] HkdfExpand(byte[] prk, byte[] info, int length)
    {
        var okm = new List<byte>();
        var t = Array.Empty<byte>();
        for (byte i = 1; okm.Count < length; i++)
        {
            using var h = new HMACSHA256(prk);
            var input = new byte[t.Length + info.Length + 1];
            t.CopyTo(input, 0);
            info.CopyTo(input, t.Length);
            input[^1] = i;
            t = h.ComputeHash(input);
            okm.AddRange(t);
        }
        return okm.Take(length).ToArray();
    }

    public static byte[] HkdfDerive(byte[]? salt, byte[] ikm, byte[] info, int length) =>
        HkdfExpand(HkdfExtract(salt, ikm), info, length);

    public static byte[] Sha256(byte[] data) => SHA256.HashData(data);
    public static byte[] Utf8(string s) => Encoding.UTF8.GetBytes(s);
}
