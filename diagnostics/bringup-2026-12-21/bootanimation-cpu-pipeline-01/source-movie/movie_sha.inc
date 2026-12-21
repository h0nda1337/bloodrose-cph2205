struct hash256 {
    uint32_t h[8];
    uint64_t total;
    unsigned char block[64];
    size_t used;
};
static uint32_t rotr32(uint32_t x, unsigned int n) { return (x >> n) | (x << (32-n)); }
static void hash_block(struct hash256 *s, const unsigned char *b)
{
    static const uint32_t k[64] = {
        0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
        0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
        0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
        0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
        0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
        0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
        0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
        0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2,
    };
    uint32_t w[64], a=s->h[0], c=s->h[2], b0=s->h[1], d=s->h[3], e=s->h[4], f=s->h[5], g=s->h[6], h=s->h[7];
    for (unsigned int i=0;i<16;i++) w[i]=(uint32_t)b[i*4]<<24|(uint32_t)b[i*4+1]<<16|(uint32_t)b[i*4+2]<<8|b[i*4+3];
    for (unsigned int i=16;i<64;i++) {
        uint32_t x=w[i-15], y=w[i-2];
        w[i]=w[i-16]+(rotr32(x,7)^rotr32(x,18)^(x>>3))+w[i-7]+(rotr32(y,17)^rotr32(y,19)^(y>>10));
    }
    for (unsigned int i=0;i<64;i++) {
        uint32_t t1=h+(rotr32(e,6)^rotr32(e,11)^rotr32(e,25))+((e&f)^(~e&g))+k[i]+w[i];
        uint32_t t2=(rotr32(a,2)^rotr32(a,13)^rotr32(a,22))+((a&b0)^(a&c)^(b0&c));
        h=g;g=f;f=e;e=d+t1;d=c;c=b0;b0=a;a=t1+t2;
    }
    s->h[0]+=a;s->h[1]+=b0;s->h[2]+=c;s->h[3]+=d;s->h[4]+=e;s->h[5]+=f;s->h[6]+=g;s->h[7]+=h;
}
static void hash_init(struct hash256 *s)
{
    *s=(struct hash256){.h={0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19}};
}
static void hash_update(struct hash256 *s, const unsigned char *b, size_t n)
{
    s->total+=n;
    while(n) {
        size_t take=64-s->used;if(take>n)take=n;
        memcpy(s->block+s->used,b,take);s->used+=take;b+=take;n-=take;
        if(s->used==64){hash_block(s,s->block);s->used=0;}
    }
}
static void hash_final(struct hash256 *s,char output[65])
{
    static const char hex[]="0123456789abcdef";
    uint64_t bits=s->total*8;
    s->block[s->used++]=0x80;
    if(s->used>56){memset(s->block+s->used,0,64-s->used);hash_block(s,s->block);s->used=0;}
    memset(s->block+s->used,0,56-s->used);
    for(unsigned int i=0;i<8;i++)s->block[56+i]=(unsigned char)(bits>>(56-i*8));
    hash_block(s,s->block);
    for(unsigned int i=0;i<32;i++){unsigned int x=(s->h[i/4]>>(24-(i%4)*8))&255;output[i*2]=hex[x>>4];output[i*2+1]=hex[x&15];}
    output[64]=0;
}

