//+------------------------------------------------------------------+
//|                                                    Journal.mqh   |
//|                  SMC Trend EA - Experts log + optional CSV file  |
//+------------------------------------------------------------------+
#ifndef SMCTREND_JOURNAL_MQH
#define SMCTREND_JOURNAL_MQH

// 日志门面：
//  - Info/Warn/Error/Trade 每次都会 PrintFormat 到 Experts 日志：
//        [SMCTrend][<level>][<module>] <message>
//  - Init(enabled=true) 时打开 Common\Files\SMCTrend\SMCTrend_<login>_<symbol>_<tf>.csv
//    （ANSI/TXT，';' 分隔，UTF-8 源码在 ANSI 下按代码页输出；不含中文日志正文）。
//  - 每行格式：<serverTime>;<level>;<module>;<sanitized message>
//    仅当文件是新创建的（大小==0）时先写表头。
//  - 文件打开/定位失败只告警一次，之后继续写 Experts 日志。
//  - Init(enabled=false) 不创建目录、不创建文件。
//  - 多个 EA 实例（不同图表/品种/账户）各写各的文件；FILE_SHARE_READ 允许外部读取。
class CJournal
  {
private:
   int               m_handle;
   bool              m_fileRequested;   // Init(enabled=true) 请求了文件输出
   bool              m_fileReady;       // 文件句柄可用
   bool              m_warned;          // 文件告警只发一次
   string            m_relativePath;    // 相对 Common\Files 的路径

   static string     ServerTimeString()
     {
      return TimeToString(TimeCurrent(), TIME_DATE | TIME_SECONDS);
     }

   // 文件名片段：仅保留字母/数字/'.'/'-'/'_'，其它字符替换为 '_'。
   static string     SanitizeFilePart(const string src)
     {
      int len = StringLen(src);
      string out = "";
      for(int i = 0; i < len; i++)
        {
         ushort ch = StringGetCharacter(src, i);
         bool keep = (ch >= 'a' && ch <= 'z') || (ch >= 'A' && ch <= 'Z') ||
                     (ch >= '0' && ch <= '9') || ch == '.' || ch == '-' || ch == '_';
         if(keep)
            out += ShortToString(ch);
         else
            out += "_";
        }
      if(out == "")
         out = "unknown";
      return out;
     }

   // CSV 正文清理：CR/LF/';' 替换为空格，并去掉首尾多余空白；避免破坏列结构。
   static string     SanitizeCsvField(const string src)
     {
      int len = StringLen(src);
      string out = "";
      for(int i = 0; i < len; i++)
        {
         ushort ch = StringGetCharacter(src, i);
         if(ch == '\r' || ch == '\n' || ch == ';')
            out += " ";
         else
            out += ShortToString(ch);
        }
      return out;
     }

   void              WarnOnce(const string message)
     {
      if(m_warned)
         return;
      m_warned = true;
      PrintFormat("[SMCTrend][WARN][Journal] %s", message);
     }

   void              Write(const string level, const string module, const string message)
     {
      string mod = (module == "") ? "EA" : module;
      // Experts 日志：原样打印，便于排查；消息中的换行由 PrintFormat 自然换行。
      PrintFormat("[SMCTrend][%s][%s] %s", level, mod, message);

      if(!m_fileRequested || !m_fileReady || m_handle == INVALID_HANDLE)
         return;

      string field = SanitizeCsvField(message);
      // 模块/级别也来自调用方，统一清理避免破坏 ';' 列结构。
      string modField = SanitizeCsvField(mod);
      string line = ServerTimeString() + ";" + level + ";" + modField + ";" + field + "\r\n";

      int len = StringLen(line);
      if(!FileWriteString(m_handle, line, len))
        {
         int err = GetLastError();
         if(m_handle != INVALID_HANDLE)
           {
            FileClose(m_handle);
            m_handle = INVALID_HANDLE;
           }
         m_fileReady = false;
         WarnOnce("CSV write failed (err=" + IntegerToString(err) +
                  "); file output disabled, Experts log only (" + m_relativePath + ")");
         return;
        }
      FileFlush(m_handle);
     }

public:
                     CJournal();
                    ~CJournal();
   bool              Init(long accountLogin, const string symbol, ENUM_TIMEFRAMES tf, bool enabled);
   void              Deinit();
   void              Info(const string module, const string message);
   void              Warn(const string module, const string message);
   void              Error(const string module, const string message);
   void              Trade(const string action, const string details);
   string            FilePath() const;
  };

//+------------------------------------------------------------------+
CJournal::CJournal()
  {
   m_handle = INVALID_HANDLE;
   m_fileRequested = false;
   m_fileReady = false;
   m_warned = false;
   m_relativePath = "";
  }

CJournal::~CJournal()
  {
   Deinit();
  }

//+------------------------------------------------------------------+
//| 初始化日志。enabled=false 仅写 Experts 日志，不创建目录/文件。     |
//| 返回 true 表示请求成功处理（文件打开失败也返回 true，已在 Experts 告警一次）。|
//+------------------------------------------------------------------+
bool CJournal::Init(long accountLogin, const string symbol, ENUM_TIMEFRAMES tf, bool enabled)
  {
   Deinit();
   m_fileRequested = false;
   m_fileReady = false;
   m_warned = false;
   m_relativePath = "";

   if(!enabled)
      return true;

   string sym = SanitizeFilePart(symbol);
   string fname = "SMCTrend_" + IntegerToString(accountLogin) + "_" + sym + "_" + EnumToString(tf) + ".csv";
   m_relativePath = "SMCTrend\\" + fname;

   // 目录不存在时创建；已存在时 FolderCreate 返回 false，不视为错误。
   ResetLastError();
   FolderCreate("SMCTrend", FILE_COMMON);

   ResetLastError();
   m_handle = FileOpen(m_relativePath,
                       FILE_READ | FILE_WRITE | FILE_TXT | FILE_ANSI | FILE_COMMON | FILE_SHARE_READ,
                       ';');
   if(m_handle == INVALID_HANDLE)
     {
      int err = GetLastError();
      WarnOnce("cannot open Common\\Files\\" + m_relativePath +
               " (err=" + IntegerToString(err) + "); CSV disabled, Experts log only");
      return true;
     }

   // 定位到文件末尾（追加写入）。
   if(!FileSeek(m_handle, 0, SEEK_END))
     {
      int err = GetLastError();
      FileClose(m_handle);
      m_handle = INVALID_HANDLE;
      WarnOnce("cannot seek to end of Common\\Files\\" + m_relativePath +
               " (err=" + IntegerToString(err) + "); CSV disabled, Experts log only");
      return true;
     }

   m_fileRequested = true;
   m_fileReady = true;

   // 新建的空文件先写表头；已有文件直接追加。
   if(FileSize(m_handle) == 0)
     {
      string header = "server_time;level;module;message\r\n";
      if(FileWriteString(m_handle, header, StringLen(header)))
         FileFlush(m_handle);
      else
        {
         int err = GetLastError();
         if(m_handle != INVALID_HANDLE)
           {
            FileClose(m_handle);
            m_handle = INVALID_HANDLE;
           }
         m_fileReady = false;
         WarnOnce("cannot write CSV header to Common\\Files\\" + m_relativePath +
                  " (err=" + IntegerToString(err) + "); CSV disabled, Experts log only");
        }
     }
   return true;
  }

//+------------------------------------------------------------------+
void CJournal::Deinit()
  {
   if(m_handle != INVALID_HANDLE)
     {
      if(m_fileReady)
         FileFlush(m_handle);
      FileClose(m_handle);
      m_handle = INVALID_HANDLE;
     }
   m_fileReady = false;
   m_fileRequested = false;
  }

//+------------------------------------------------------------------+
void CJournal::Info(const string module, const string message)
  {
   Write("INFO", module, message);
  }

void CJournal::Warn(const string module, const string message)
  {
   Write("WARN", module, message);
  }

void CJournal::Error(const string module, const string message)
  {
   Write("ERROR", module, message);
  }

//+------------------------------------------------------------------+
//| 交易日志：Write 的第二参数为 tradeAction（存于 CSV 的 module 列），|
//| 其余字段存于 message 列。                                       |
//+------------------------------------------------------------------+
void CJournal::Trade(const string action, const string details)
  {
   Write("TRADE", action, details);
  }

//+------------------------------------------------------------------+
string CJournal::FilePath() const
  {
   return m_relativePath;
  }

#endif // SMCTREND_JOURNAL_MQH
