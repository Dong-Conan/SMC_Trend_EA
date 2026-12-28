//+------------------------------------------------------------------+
//|                                               InstanceLock.mqh   |
//|                  SMC Trend EA - per account+symbol chart lock    |
//+------------------------------------------------------------------+
#ifndef SMCTREND_INSTANCELOCK_MQH
#define SMCTREND_INSTANCELOCK_MQH

// 每账户+每品种的单实例锁，使用终端 GlobalVariable 持久化：
//   锁名          : "SMCT_<login>_LOCK_<symbol>"
//   GV m_tokenName: double token（<=45bit 的整数，double 可精确表示；0.0 表示空闲）
//   GV m_expiryName = m_tokenName + "T" : double 到期时间 = TimeLocal() epoch 秒 + timeout
//
// 语义：
//  - 仅当 GV 缺失或已过期时，通过 GlobalVariableSetOnCondition 原子抢占；
//  - 锁主每次 Heartbeat()/IsOwner() 续期自己的到期时间；
//  - 非锁主只读检查，不写任何 GV；
//  - Strategy Tester / 优化模式强制禁用锁并视为锁主（IsOwner()==true）；
//  - enabled=false 时同样视为禁用/锁主，不触碰任何 GV。
class CInstanceLock
  {
private:
   string            m_symbol;
   long              m_login;
   string            m_tokenName;
   string            m_expiryName;
   int               m_timeoutSeconds;
   bool              m_enabled;       // 实际是否启用锁（测试器或输入关闭时为 false）
   bool              m_isTester;
   bool              m_owner;
   bool              m_initialized;
   long              m_token;         // 自己当前持有的 token；0 表示未持有

   // 生成 <=45bit 的小整数 token（< 2^53，double 精确），并避免等于 avoidToken。
   long              MakeToken(const long avoidToken) const
     {
      for(int i = 0; i < 16; i++)
        {
         long t = ((long)(GetTickCount() & 0xFFFFFF) << 18)
                  ^ ((long)(ChartID() & 0x7FFFF) << 6)
                  ^ (long)(MathRand() & 0x3F);
         if(t == 0)
            t = 1;
         if(t != avoidToken)
            return t;
        }
      long fallback = ((long)(MathRand() & 0x7FFF) << 8) + 17;
      if(fallback == avoidToken)
         fallback++;
      return fallback;
     }

   // 未持有锁（或已失去）时尝试抢占：仅 free(0.0) 或已过期的锁可被 CAS 替换。
   bool              TryClaim(const long now)
     {
      double curTok = 0.0;
      if(!GlobalVariableGet(m_tokenName, curTok))
        {
         // 首次创建：写入空闲哨兵 0.0；真正的所有权由后续 CAS 决定。
         if(GlobalVariableSet(m_tokenName, 0.0) == 0.0)
            return false;
         if(!GlobalVariableGet(m_tokenName, curTok))
            return false;
        }

      if(curTok != 0.0)
        {
         double curExpiry = 0.0;
         if(GlobalVariableGet(m_expiryName, curExpiry) && curExpiry > (double)now)
            return false; // 其它实例的有效锁；只观察，不写 GV
        }

      long newTok = MakeToken((long)curTok);

      // 先写入拟持有租约的到期时间，再 CAS token。若 CAS 失败（别的实例抢先），
      // 该 expiry 只是给胜者的租约时间，不会造成所有权误判。
      // GlobalVariableSet 失败时不 claim 所有权。
      if(GlobalVariableSet(m_expiryName, (double)(now + m_timeoutSeconds)) == 0.0)
         return false;
      if(!GlobalVariableSetOnCondition(m_tokenName, (double)newTok, curTok))
         return false;
      // CAS 成功后再核对 token 仍是自己的（防止被后续抢占者覆盖）。
      double verify = 0.0;
      if(!GlobalVariableGet(m_tokenName, verify) || verify != (double)newTok)
         return false;

      m_token = newTok;
      m_owner = true;
      return true;
     }

public:
                     CInstanceLock();
   bool              Init(const string symbol, long accountLogin, int timeoutSeconds, bool enabled);
   bool              IsOwner();
   void              Heartbeat();
   void              Release();
   string            Name() const;
  };

//+------------------------------------------------------------------+
CInstanceLock::CInstanceLock()
  {
   m_symbol = "";
   m_login = 0;
   m_tokenName = "";
   m_expiryName = "";
   m_timeoutSeconds = 3;
   m_enabled = false;
   m_isTester = false;
   m_owner = false;
   m_initialized = false;
   m_token = 0;
  }

//+------------------------------------------------------------------+
//| 初始化并尝试立即抢占。                                          |
//| 返回 true：已持有锁，或锁被禁用（测试器/优化/输入关闭）；        |
//| 返回 false：锁已启用但当前未持有（其它实例持有或 GV 写入失败）， |
//|             此时仍可通过 IsOwner()/Heartbeat() 在之后抢占过期锁。|
//+------------------------------------------------------------------+
bool CInstanceLock::Init(const string symbol, long accountLogin, int timeoutSeconds, bool enabled)
  {
   m_initialized = false;
   m_owner = false;
   m_token = 0;
   m_enabled = false;
   m_symbol = symbol;
   m_login = accountLogin;
   if(symbol == "")
      return false;
   if(timeoutSeconds < 3)
      timeoutSeconds = 3;
   m_timeoutSeconds = timeoutSeconds;
   m_tokenName = "SMCT_" + IntegerToString(accountLogin) + "_LOCK_" + symbol;
   m_expiryName = m_tokenName + "T";

   // MQL_TESTER 为真即涵盖测试器与优化；额外检查 MQL_OPTIMIZATION 作为双保险。
   m_isTester = (MQLInfoInteger(MQL_TESTER) != 0 || MQLInfoInteger(MQL_OPTIMIZATION) != 0);
   if(m_isTester || !enabled)
     {
      m_enabled = false;
      m_owner = true;      // 锁禁用时 IsOwner() 恒为 true
      m_initialized = true;
      return true;
     }

   m_enabled = true;
   m_initialized = true;
   MathSrand((int)(GetTickCount() ^ (uint)ChartID() ^ (uint)MathRand()));
   Heartbeat();            // 立即尝试抢占；失败则保持 observer 状态
   return m_owner;
  }

//+------------------------------------------------------------------+
//| 锁主：若 token 仍是自己的则续期；若 token 被覆盖则失去所有权。     |
//| 非锁主：锁缺失/过期时尝试 CAS 抢占，否则保持观察者。              |
//+------------------------------------------------------------------+
void CInstanceLock::Heartbeat()
  {
   if(!m_initialized)
      return;
   if(!m_enabled)
     {
      m_owner = true;
      return;
     }

   long now = (long)TimeLocal();
   if(m_owner)
     {
      double cur = 0.0;
      if(m_token != 0 && GlobalVariableGet(m_tokenName, cur) && cur == (double)m_token)
        {
         // token 仍属于自己：续期。写失败时保留旧 expiry，下次心跳重试；
         // 若旧 expiry 已过期，其它实例可抢占，本题在下次心跳检测到 token 变化后让出。
         GlobalVariableSet(m_expiryName, (double)(now + m_timeoutSeconds));
         return;
        }
      m_owner = false; // token 丢失或已被其它实例接管
     }
   TryClaim(now);
  }

//+------------------------------------------------------------------+
//| 每次调用先续期（锁主）或尝试抢占（observer），返回当前是否锁主。  |
//| 锁被禁用（测试器/优化/输入关闭）时恒返回 true。                  |
//+------------------------------------------------------------------+
bool CInstanceLock::IsOwner()
  {
   if(!m_initialized)
      return false;
   if(!m_enabled)
     {
      m_owner = true;
      return true;
     }
   Heartbeat();
   return m_owner;
  }

//+------------------------------------------------------------------+
//| 释放锁：仅当 token GV 当前值等于自己的 token 时才删除两个 GV。   |
//| 先删 expiry，再复核 token 后删除 token，尽量减少误删新锁主 GV。  |
//+------------------------------------------------------------------+
void CInstanceLock::Release()
  {
   if(m_initialized && m_enabled && m_token != 0)
     {
      double cur = 0.0;
      if(GlobalVariableGet(m_tokenName, cur) && cur == (double)m_token)
        {
         GlobalVariableDel(m_expiryName);
         double recheck = 0.0;
         if(GlobalVariableGet(m_tokenName, recheck) && recheck == (double)m_token)
            GlobalVariableDel(m_tokenName);
        }
     }
   m_owner = false;
   m_token = 0;
   m_initialized = false;
  }

//+------------------------------------------------------------------+
string CInstanceLock::Name() const
  {
   return m_tokenName;
  }

#endif // SMCTREND_INSTANCELOCK_MQH
