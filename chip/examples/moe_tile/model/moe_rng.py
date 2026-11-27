"""Deterministic integer PRNG of the moe-tile golden model: splitmix64 (Steele, Lea, Flood 2014).

state += 0x9E3779B97F4A7C15; z = state; z = (z ^ z >> 30) * 0xBF58476D1CE4E5B9; z = (z ^ z >> 27) * 0x94D049BB133111EB;
output z ^ z >> 31, all modulo 2^64. Independent streams are derived from (seed, labels...) so that one purpose (weights of
one expert, the router, the embeddings, the tokens, the calibration inputs) never shares numbers with another, and a
change in one place does not move the others.
"""

MASK = (1 << 64) - 1
GOLDEN = 0x9E3779B97F4A7C15


def _mix(z):
    z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK
    z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK
    return z ^ (z >> 31)


def _label(x):
    """A label (int or str) as a 64-bit integer: ints as they are, strings by FNV-1a over their UTF-8 bytes."""
    if isinstance(x, int):
        return x & MASK
    h = 0xCBF29CE484222325
    for byte in x.encode():
        h = ((h ^ byte) * 0x100000001B3) & MASK
    return h


class Rng:
    def __init__(self, seed, *labels):
        s = _label(seed)
        for lab in labels:
            s = _mix((s + GOLDEN) & MASK ^ _label(lab))
        self.state = s

    def u64(self):
        self.state = (self.state + GOLDEN) & MASK
        return _mix(self.state)

    def below(self, n):
        """Uniform integer in 0..n-1 (n > 0): rejection on the top of the 64-bit range, so there is no modulo bias."""
        limit = MASK + 1 - ((MASK + 1) % n)
        while True:
            v = self.u64()
            if v < limit:
                return v % n

    def uniforms16(self, count):
        """`count` independent integers uniform in [0, 2^16): four per 64-bit draw."""
        out = []
        while len(out) < count:
            v = self.u64()
            out.extend((v >> (16 * i)) & 0xFFFF for i in range(4))
        return out[:count]

    def normal(self, shift):
        """Integer approximately normal with mean 0 and standard deviation about 2^16 / 2^shift: the sum of twelve
        uniforms in [0, 2^16) minus 6 * 2^16 (Irwin-Hall: variance 12 * (2^32 - 1) / 12 ~ 2^32, so sigma ~ 2^16),
        shifted right with round half up. The tails stop at about six sigma."""
        z = sum(self.uniforms16(12)) - 12 * (1 << 15)
        return (z + (1 << (shift - 1))) >> shift if shift else z

    def unit(self):
        """A float in [0, 1) with 53 bits. Only the synthetic-trace generator uses floats; the model never does."""
        return (self.u64() >> 11) / float(1 << 53)
