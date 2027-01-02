package com.daymark.companion.data.local

import android.content.Context
import androidx.room.Dao
import androidx.room.Database
import androidx.room.Entity
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.PrimaryKey
import androidx.room.Query
import androidx.room.Room
import androidx.room.RoomDatabase
import androidx.room.migration.Migration
import androidx.sqlite.db.SupportSQLiteDatabase
import kotlinx.coroutines.flow.Flow

/** 离线待补传操作实体（依托 clientId 与电脑端幂等去重）。 */
@Entity(tableName = "offline_ops")
data class OfflineOpEntity(
    @PrimaryKey val clientId: String,
    val pcId: String,
    val kind: String, // "todo" | "inbox" | "daily" | "clipboard"
    val summary: String,
    val payloadJson: String,
    val retryCount: Int = 0,
    val lastError: String = "",
    val createdAt: Long = System.currentTimeMillis(),
)

/** 最近同步的待办缓存，离线打开 App 依然可读。 */
@Entity(tableName = "cached_todos")
data class CachedTodoEntity(
    @PrimaryKey val id: Long,
    val title: String,
    val notes: String,
    val done: Boolean,
    val priority: Int,
    val tagsCsv: String,
    val dueAt: Long?,
    val pinned: Boolean,
    val filterTag: String,
)

/** 最近同步的收件箱缓存。 */
@Entity(tableName = "cached_inbox")
data class CachedInboxEntity(
    @PrimaryKey val id: String,
    val title: String,
    val body: String,
    val source: String,
    val state: String,
    val createdAt: Long,
)

/** 收藏的离线 Markdown 笔记缓存（断网仍可全文阅读）。 */
@Entity(tableName = "cached_notes")
data class CachedNoteEntity(
    @PrimaryKey val uid: String,
    val title: String,
    val body: String,
    val folder: String,
    val tagsCsv: String,
    val pinned: Boolean,
    val wordCount: Int,
    val updatedAt: Long,
    val favoritedAt: Long = System.currentTimeMillis(),
)

@Dao
interface OfflineOpDao {
    @Query("SELECT * FROM offline_ops ORDER BY createdAt ASC")
    fun observeAll(): Flow<List<OfflineOpEntity>>

    @Query("SELECT COUNT(*) FROM offline_ops")
    fun observeCount(): Flow<Int>

    @Query("SELECT * FROM offline_ops ORDER BY createdAt ASC")
    suspend fun listAll(): List<OfflineOpEntity>

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun insert(op: OfflineOpEntity)

    @Query("DELETE FROM offline_ops WHERE clientId = :clientId")
    suspend fun deleteById(clientId: String)

    @Query("DELETE FROM offline_ops")
    suspend fun clearAll()

    @Query("UPDATE offline_ops SET retryCount = retryCount + 1, lastError = :err WHERE clientId = :clientId")
    suspend fun markFailed(clientId: String, err: String)
}

@Dao
interface CacheDao {
    @Query("SELECT * FROM cached_todos WHERE filterTag = :filterTag ORDER BY pinned DESC, priority DESC, id DESC")
    suspend fun getTodos(filterTag: String): List<CachedTodoEntity>

    @Query("DELETE FROM cached_todos WHERE filterTag = :filterTag")
    suspend fun clearTodos(filterTag: String)

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsertTodos(items: List<CachedTodoEntity>)

    @Query("SELECT * FROM cached_inbox ORDER BY createdAt DESC")
    suspend fun getInbox(): List<CachedInboxEntity>

    @Query("DELETE FROM cached_inbox")
    suspend fun clearInbox()

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsertInbox(items: List<CachedInboxEntity>)
}

@Dao
interface NoteCacheDao {
    @Query("SELECT * FROM cached_notes ORDER BY favoritedAt DESC")
    fun observeFavorites(): Flow<List<CachedNoteEntity>>

    @Query("SELECT * FROM cached_notes ORDER BY favoritedAt DESC")
    suspend fun getFavorites(): List<CachedNoteEntity>

    @Query("SELECT * FROM cached_notes WHERE uid = :uid LIMIT 1")
    suspend fun getByUid(uid: String): CachedNoteEntity?

    @Query("SELECT EXISTS(SELECT 1 FROM cached_notes WHERE uid = :uid)")
    suspend fun isFavorited(uid: String): Boolean

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsert(note: CachedNoteEntity)

    @Query("DELETE FROM cached_notes WHERE uid = :uid")
    suspend fun deleteByUid(uid: String)
}

@Database(
    entities = [
        OfflineOpEntity::class,
        CachedTodoEntity::class,
        CachedInboxEntity::class,
        CachedNoteEntity::class,
    ],
    version = 2,
    exportSchema = false,
)
abstract class AppDatabase : RoomDatabase() {
    abstract fun offlineOpDao(): OfflineOpDao
    abstract fun cacheDao(): CacheDao
    abstract fun noteCacheDao(): NoteCacheDao

    companion object {
        private val MIGRATION_1_2 = object : Migration(1, 2) {
            override fun migrate(db: SupportSQLiteDatabase) {
                db.execSQL(
                    """
                    CREATE TABLE IF NOT EXISTS `cached_notes` (
                        `uid` TEXT NOT NULL,
                        `title` TEXT NOT NULL,
                        `body` TEXT NOT NULL,
                        `folder` TEXT NOT NULL,
                        `tagsCsv` TEXT NOT NULL,
                        `pinned` INTEGER NOT NULL,
                        `wordCount` INTEGER NOT NULL,
                        `updatedAt` INTEGER NOT NULL,
                        `favoritedAt` INTEGER NOT NULL,
                        PRIMARY KEY(`uid`)
                    )
                    """.trimIndent()
                )
            }
        }

        fun build(context: Context): AppDatabase =
            Room.databaseBuilder(context.applicationContext, AppDatabase::class.java, "daymark_companion.db")
                .addMigrations(MIGRATION_1_2)
                .fallbackToDestructiveMigration()
                .build()
    }
}
