/* WU-BOM-001. Freestanding C, no host libraries. The first 256 KiB are for the host. */
typedef unsigned int U;
typedef unsigned char B;
enum { MAX_FIELDS=256, MAX_INPUT=180224, TABLE=16384 };
typedef struct { U start, length; } Span;
typedef struct { Span key; U row; } Seen;
static B text[MAX_INPUT];
static Seen mpns[TABLE], refs[TABLE];
static Span cells[MAX_FIELDS];
static U field_index[4];
static U input_size, cursor, used, at, capacity, issues, fail;
static const B *source;
static B *dest;
static B delimiter;
enum { MPN, MAKER, QUANTITY, REFERENCES };
enum { NOMPN, BADQ, DUPREF, NOMAKER, SHAPE, REPEAT };
static const char *codes[] = {
  "MISSING_MPN","INVALID_QUANTITY","DUPLICATE_REFERENCE","MISSING_MANUFACTURER",
  "FIELD_COUNT_MISMATCH","REPEATED_MPN"
};
static const char *messages[] = {
  "Missing part number","Use a positive integer","Reference already present on row ",
  "Missing manufacturer","Column count does not match header","Part also occurs on row "
};
static const char *headers[][14] = {
 {"mpn","mfrpn","mfrpart","mfrpartno","mfrpartnumber","mfgpn","manufacturerpartno",
  "manufacturerpartnumber","partnumber","partno","pn",0},
 {"manufacturer","maker","manufacturername","mfr","mfg","manuf","supplier","mfgr",0},
 {"quantity","qty","qnty","count","qtyperboard","quantityperboard",0},
 {"references","designators","ref","refs","refdes","refdesig","designator",
  "referencedesignators","referencedesignator","reference","refdesignators",0}
};

static int space(B c) { return c==' ' || (c>=9 && c<=13); }
static B lower(B c) { return c>='A' && c<='Z' ? c+32 : c; }
static void put(B c) {
 if (at>=capacity) { fail=1; return; }
 dest[at++]=c;
}
static void write_string(const char* s) { while (*s) put((B)*s++); }
static void decimal(U n) {
 B digits[10]; U size=0;
 do {digits[size++]=(B)('0'+n%10);n/=10;} while(n);
 while(size) put(digits[--size]);
}
static void report(U row,U code,U earlier) {
 if (issues++) put(',');
 write_string("{\"row\":"); decimal(row);
 write_string(",\"severity\":\"");
 write_string(code==NOMAKER || code==REPEAT ? "warning" : "error");
 write_string("\",\"code\":\""); write_string(codes[code]);
 write_string("\",\"message\":\""); write_string(messages[code]);
 if (earlier) decimal(earlier);
 write_string("\"}");
}

/* Scan only the first logical record, ignoring delimiters inside quotes. */
static B select_separator(void) {
 U commas=0, semis=0, tabs=0; int quoted=0;
 for(U i=cursor;i<input_size;i++) {
  B c=source[i];
  if(c=='"') quoted=!quoted;
  if(quoted) continue;
  if(c=='\n'||c=='\r') break;
  commas+=c==','; semis+=c==';'; tabs+=c=='\t';
 }
 if(tabs>commas && tabs>semis) return '\t';
 return semis>commas ? ';' : ',';
}
static void skip_empty(void) {
 while(cursor<input_size && (source[cursor]=='\r'||source[cursor]=='\n')) ++cursor;
}

/* Decode cells once. Spans refer to this invocation's decoded text. */
static U next_record(int *malformed) {
 U count=0;
 *malformed=0;
 for(;;) {
  U begin=used;
  int quoted=0, closed=0;
  if(cursor<input_size && source[cursor]=='"') {quoted=1; cursor++;}
  while(cursor<input_size) {
   B c=source[cursor];
   if(quoted && c=='"') {
    ++cursor;
    if(cursor<input_size && source[cursor]=='"'){ text[used++]='"'; ++cursor; }
    else { quoted=0; closed=1; }
    continue;
   }
   if(!quoted && (c==delimiter || c=='\r' || c=='\n')) break;
   if(closed && !space(c)) *malformed=1;
   text[used++]=c; ++cursor;
  }
  if(quoted) *malformed=1;
  U end=used;
  while(begin<end && space(text[begin])) ++begin;
  while(end>begin && space(text[end-1])) --end;
  if(count<MAX_FIELDS){ cells[count].start=begin; cells[count].length=end-begin; }
  ++count;
  if(cursor==input_size || source[cursor]!=delimiter) break;
  ++cursor;
 }
 skip_empty(); return count;
}
static int alias(Span s, const char *candidate) {
 for(U i=0;i<s.length;i++){
  B c=lower(text[s.start+i]);
  if((c>='a'&&c<='z')||(c>='0'&&c<='9')) {
   if(!*candidate || c!=(B)*candidate++) return 0;
  }
 }
 return *candidate==0;
}
static int map_columns(U fields) {
 if(fields>MAX_FIELDS) return 0;
 for(U k=0;k<4;k++){
  field_index[k]=MAX_FIELDS;
  for(U j=0;j<fields;j++) for(U a=0;headers[k][a];a++) {
   if(alias(cells[j],headers[k][a])){
    if(field_index[k]!=MAX_FIELDS) return 0;
    field_index[k]=j;
    break;
   }
  }
  if(field_index[k]==MAX_FIELDS) return 0;
 }
 return 1;
}
static int positive(Span s){
 int nonzero=0;
 for(U i=0;i<s.length;i++) {
  B c=text[s.start+i];
  if(i==0 && c=='+') continue;
  if(c<'0'||c>'9') return 0;
  nonzero|=(c!='0');
 }
 return nonzero;
}
static U remember(Seen *table,Span s,U row) {
 U hash=2166136261u;
 for(U i=0;i<s.length;i++) hash=(hash^text[s.start+i])*16777619u;
 for(U probe=0;probe<TABLE;probe++) {
  Seen *p=table+((hash+probe)&(TABLE-1));
  if(!p->row){
   p->row=row; p->key.start=s.start; p->key.length=s.length;
   return 0;
  }
  if(p->key.length!=s.length) continue;
  U i=0;
  while(i<s.length && text[s.start+i]==text[p->key.start+i]) ++i;
  if(i==s.length) return p->row;
 }
 fail=1; return 0;
}
static int ref_sep(B c){return space(c) || c==',' || c==';';}
static void inspect(U row) {
 Span part=cells[field_index[MPN]], names=cells[field_index[REFERENCES]];
 if(!part.length) report(row,NOMPN,0);
 else {
  U first=remember(mpns,part,row);
  if(first) report(row,REPEAT,first);
 }
 if(!cells[field_index[MAKER]].length) report(row,NOMAKER,0);
 if(!positive(cells[field_index[QUANTITY]])) report(row,BADQ,0);
 U i=names.start, end=i+names.length;
 while(i<end){
  while(i<end && ref_sep(text[i])) ++i;
  U a=i;
  while(i<end && !ref_sep(text[i])) {text[i]=lower(text[i]);++i;}
  if(i>a) {
   Span ref={a,i-a}; U first=remember(refs,ref,row);
   if(first) report(row,DUPREF,first);
  }
 }
}
__attribute__((export_name("solve")))
U solve(U in,U length,U out,U cap) {
 U memory=__builtin_wasm_memory_size(0)*65536u;
 if(length>MAX_INPUT || in>memory || length>memory-in || out>memory || cap>memory-out)
   return 0;
 source=(const B *)in; dest=(B *)out;
 input_size=length;capacity=cap;cursor=used=at=issues=fail=0;
 if(length>2 && source[0]==239 && source[1]==187 && source[2]==191)cursor=3;
 for(U i=0;i<TABLE;i++){mpns[i].row=0;refs[i].row=0;}
 skip_empty();delimiter=select_separator();
 U rows=0;
 write_string("{\"issues\":[");
 if(cursor<length) {
  int malformed;
  U width=next_record(&malformed);
  int valid=!malformed && map_columns(width);
  if(!valid) report(1,SHAPE,0);
  while(cursor<length && !fail) {
   U n=next_record(&malformed); ++rows;
   if(malformed || n!=width) report(rows+1,SHAPE,0);
   else if(valid) inspect(rows+1);
  }
 }
 write_string("],\"row_count\":");decimal(rows);put('}');
 return fail ? 0 : at;
}
