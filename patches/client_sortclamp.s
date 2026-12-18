// client.nro: bucket-sort index clamp (crash after opening a door, crash report 2026-12-04).
// The client sorts renderables into 32 depth buckets:
//   bucket = 31 - (int)((dist - min) * 31.9999 / (max - min))
// An entity with an extreme distance makes the product overflow to inf; fcvtzs then gives
// INT_MAX and the bucket list write at 0x2565e4 lands gigabytes off the stack. The original
// "fcvtzs w18,s2 / sub w18,w14,w18 / smaddl x18,w18,w15,x16" at 0x2565d4 becomes "b _start";
// the index is clamped to 0..31 (w14 = 31, w15 = 0x28 entry size, x16 = bucket array).
.global _start
_start:
    fcvtzs w18, s2
    sub    w18, w14, w18
    cmp    w18, #0
    csel   w18, wzr, w18, lt
    cmp    w18, w14
    csel   w18, w14, w18, gt
    smaddl x18, w18, w15, x16
    b      RET
