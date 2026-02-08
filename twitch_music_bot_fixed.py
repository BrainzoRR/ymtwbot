import asyncio
import os
import json
from typing import Dict, Set, Optional, List
from datetime import datetime, timedelta
from collections import defaultdict, deque

try:
    from twitchio.ext import commands
    from yandex_music import Client
    from dotenv import load_dotenv
except ImportError:
    print("Устанавливаю необходимые библиотеки...")
    import subprocess
    subprocess.run(["pip", "install", "twitchio", "yandex-music", "python-dotenv"], check=True)
    from twitchio.ext import commands
    from yandex_music import Client
    from dotenv import load_dotenv


class TrackQueue:
    """Очередь треков"""
    def __init__(self, max_size: int = 20):
        self.queue: deque = deque(maxlen=max_size)
        self.history: deque = deque(maxlen=50)
        
    def add(self, track_info: dict):
        """Добавить трек в очередь"""
        self.queue.append(track_info)
    
    def get_next(self) -> Optional[dict]:
        """Получить следующий трек"""
        if self.queue:
            track = self.queue.popleft()
            self.history.append(track)
            return track
        return None
    
    def clear(self):
        """Очистить очередь"""
        self.queue.clear()
    
    def get_queue_list(self) -> List[dict]:
        """Получить список треков в очереди"""
        return list(self.queue)
    
    def size(self) -> int:
        """Размер очереди"""
        return len(self.queue)


class MusicVote:
    """Класс для управления голосованием"""
    def __init__(self, track_info: str, track_data: dict, requested_by: str, vote_type: str = "track"):
        self.track_info = track_info
        self.track_data = track_data
        self.requested_by = requested_by
        self.vote_type = vote_type
        self.yes_votes: Set[str] = set()
        self.no_votes: Set[str] = set()
        self.started_at = datetime.now()
        self.duration = 60
        
    def add_vote(self, user: str, vote: bool) -> bool:
        """Добавить голос"""
        user_lower = user.lower()
        
        if vote:
            self.no_votes.discard(user_lower)
            if user_lower in self.yes_votes:
                return False
            self.yes_votes.add(user_lower)
        else:
            self.yes_votes.discard(user_lower)
            if user_lower in self.no_votes:
                return False
            self.no_votes.add(user_lower)
        return True
    
    def get_result(self) -> tuple[int, int]:
        """Возвращает (да, нет)"""
        return len(self.yes_votes), len(self.no_votes)
    
    def is_expired(self) -> bool:
        """Проверка истечения времени"""
        return datetime.now() > self.started_at + timedelta(seconds=self.duration)
    
    def time_remaining(self) -> int:
        """Оставшееся время в секундах"""
        remaining = (self.started_at + timedelta(seconds=self.duration) - datetime.now()).total_seconds()
        return max(0, int(remaining))


class TwitchMusicBotAdvanced(commands.Bot):
    def __init__(self, token: str, channel: str, yandex_token: str):
        # Инициализация с токеном
        super().__init__(
            token=token,
            prefix='!',
            initial_channels=[channel]
        )
        self.channel_name = channel
        self.yandex_token = yandex_token
        self.yandex_client: Optional[Client] = None
        self.current_vote: Optional[MusicVote] = None
        self.track_queue = TrackQueue()
        
        # Голосования за скип
        self.skip_votes: Set[str] = set()
        self.skip_threshold = 5
        self.last_skip_reset = datetime.now()
        
        # Кулдауны
        self.cooldowns: Dict[str, datetime] = defaultdict(lambda: datetime.now() - timedelta(hours=1))
        
        # Черный список треков
        self.blacklist: Set[str] = set()
        
        # Статистика
        self.stats = {
            'tracks_played': 0,
            'votes_total': 0,
            'skips_total': 0,
            'top_requesters': defaultdict(int)
        }
        
        # Загрузка данных
        self.load_data()
    
    def load_data(self):
        """Загрузка сохраненных данных"""
        try:
            if os.path.exists('bot_data.json'):
                with open('bot_data.json', 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    self.blacklist = set(data.get('blacklist', []))
                    self.stats = data.get('stats', self.stats)
        except Exception as e:
            print(f"Ошибка загрузки данных: {e}")
    
    def save_data(self):
        """Сохранение данных"""
        try:
            data = {
                'blacklist': list(self.blacklist),
                'stats': self.stats
            }
            with open('bot_data.json', 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"Ошибка сохранения данных: {e}")
    
    async def event_ready(self):
        """Подключение бота"""
        print(f'✅ Бот подключен к каналу: {self.channel_name}')
        print(f'🤖 Бот запущен как: {self.nick}')
        
        # Подключение к Яндекс.Музыке
        try:
            self.yandex_client = Client(self.yandex_token).init()
            print('🎵 Подключено к Яндекс.Музыке')
            
            # Проверка доступности API
            status = self.yandex_client.account_status()
            if status:
                print(f'👤 Аккаунт: {status.account.display_name if status.account else "N/A"}')
        except Exception as e:
            print(f'❌ Ошибка подключения к Яндекс.Музыке: {e}')
            print('⚠️  Бот будет работать без функций управления музыкой')
        
        # Запуск фоновых задач
        asyncio.create_task(self.check_votes())
        asyncio.create_task(self.reset_skip_votes())
        asyncio.create_task(self.auto_save())
    
    async def event_message(self, message):
        """Обработка сообщений"""
        if message.echo:
            return
        await self.handle_commands(message)
    
    def is_mod_or_vip(self, ctx) -> bool:
        """Проверка прав"""
        if ctx.author.is_mod or ctx.author.is_broadcaster:
            return True
        if ctx.author.badges:
            return 'vip' in [badge.name for badge in ctx.author.badges]
        return False
    
    def check_cooldown(self, user: str, command: str, cooldown_seconds: int = 30) -> bool:
        """Проверка кулдауна"""
        key = f"{user}:{command}"
        now = datetime.now()
        if now < self.cooldowns[key] + timedelta(seconds=cooldown_seconds):
            remaining = int((self.cooldowns[key] + timedelta(seconds=cooldown_seconds) - now).total_seconds())
            return False, remaining
        self.cooldowns[key] = now
        return True, 0
    
    async def auto_save(self):
        """Автосохранение каждые 5 минут"""
        while True:
            await asyncio.sleep(300)
            self.save_data()
    
    async def reset_skip_votes(self):
        """Сброс голосов за скип"""
        while True:
            await asyncio.sleep(300)
            self.skip_votes.clear()
            self.last_skip_reset = datetime.now()
    
    async def check_votes(self):
        """Проверка голосований"""
        while True:
            await asyncio.sleep(5)
            
            if self.current_vote and self.current_vote.is_expired():
                await self.end_vote()
    
    async def end_vote(self):
        """Завершение голосования"""
        if not self.current_vote:
            return
        
        vote = self.current_vote
        yes, no = vote.get_result()
        channel = self.get_channel(self.channel_name)
        
        self.stats['votes_total'] += yes + no
        
        if vote.vote_type == "track":
            if yes > no:
                await channel.send(
                    f'✅ Голосование завершено! ЗА: {yes}, ПРОТИВ: {no}. '
                    f'Трек "{vote.track_info}" добавлен в очередь! 🎵'
                )
                
                # Добавление в очередь
                self.track_queue.add({
                    'info': vote.track_info,
                    'data': vote.track_data,
                    'requested_by': vote.requested_by,
                    'votes': {'yes': yes, 'no': no}
                })
                
                self.stats['top_requesters'][vote.requested_by] += 1
                
                await channel.send(f'📋 В очереди треков: {self.track_queue.size()}')
            else:
                await channel.send(
                    f'❌ Голосование завершено! ЗА: {yes}, ПРОТИВ: {no}. Трек отклонен.'
                )
        
        self.current_vote = None
    
    async def search_track(self, query: str) -> Optional[dict]:
        """Поиск трека в Яндекс.Музыке"""
        if not self.yandex_client:
            return None
        
        try:
            search_result = self.yandex_client.search(query, type_='track')
            
            if search_result.tracks and search_result.tracks.results:
                track = search_result.tracks.results[0]
                
                artists = ', '.join([artist.name for artist in track.artists]) if track.artists else 'Unknown'
                
                return {
                    'id': track.id,
                    'title': track.title,
                    'artists': artists,
                    'duration': track.duration_ms // 1000 if track.duration_ms else 0,
                    'query': query
                }
            return None
        except Exception as e:
            print(f"Ошибка поиска трека: {e}")
            return None
    
    @commands.command(name='track', aliases=['request'])
    async def request_track(self, ctx: commands.Context):
        """Запрос трека"""
        if not self.is_mod_or_vip(ctx):
            return
        
        if self.current_vote:
            await ctx.send(f'⚠️ @{ctx.author.name}, сейчас идет другое голосование!')
            return
        
        # Получение названия трека
        track_query = ctx.message.content.split(' ', 1)
        if len(track_query) < 2:
            await ctx.send(
                f'❌ @{ctx.author.name}, укажи название трека! '
                f'Пример: !track Metallica - Nothing Else Matters'
            )
            return
        
        track_name = track_query[1].strip()
        
        # Проверка черного списка
        if track_name.lower() in self.blacklist:
            await ctx.send(f'⛔ @{ctx.author.name}, этот трек в черном списке!')
            return
        
        # Поиск трека
        await ctx.send(f'🔍 Ищу трек...')
        track_data = await self.search_track(track_name)
        
        if not track_data:
            await ctx.send(f'❌ Трек не найден. Попробуй другой запрос.')
            return
        
        track_info = f"{track_data['artists']} - {track_data['title']}"
        
        # Создание голосования
        self.current_vote = MusicVote(track_info, track_data, ctx.author.name, "track")
        
        duration_min = track_data['duration'] // 60
        duration_sec = track_data['duration'] % 60
        
        await ctx.send(
            f'🎵 @{ctx.author.name} предлагает: "{track_info}" '
            f'({duration_min}:{duration_sec:02d}). '
            f'Голосуйте !yes или !no (60 сек)'
        )
    
    @commands.command(name='yes', aliases=['+', 'да'])
    async def vote_yes(self, ctx: commands.Context):
        """Голосование ЗА"""
        if not self.current_vote:
            return
        
        if self.current_vote.add_vote(ctx.author.name, True):
            yes, no = self.current_vote.get_result()
            time_left = self.current_vote.time_remaining()
            if yes == 1 or yes % 3 == 0:
                await ctx.send(f'✅ Счет: ЗА {yes} - ПРОТИВ {no} | ⏱️ {time_left}с')
    
    @commands.command(name='no', aliases=['-', 'нет'])
    async def vote_no(self, ctx: commands.Context):
        """Голосование ПРОТИВ"""
        if not self.current_vote:
            return
        
        if self.current_vote.add_vote(ctx.author.name, False):
            yes, no = self.current_vote.get_result()
            time_left = self.current_vote.time_remaining()
            if no == 1 or no % 3 == 0:
                await ctx.send(f'❌ Счет: ЗА {yes} - ПРОТИВ {no} | ⏱️ {time_left}с')
    
    @commands.command(name='voteskip', aliases=['skip'])
    async def vote_skip_track(self, ctx: commands.Context):
        """Голосование за скип"""
        user = ctx.author.name.lower()
        
        if user in self.skip_votes:
            await ctx.send(f'⚠️ @{ctx.author.name}, ты уже проголосовал!')
            return
        
        self.skip_votes.add(user)
        votes_needed = self.skip_threshold - len(self.skip_votes)
        
        if len(self.skip_votes) >= self.skip_threshold:
            await ctx.send(f'⏭️ Набрано {self.skip_threshold} голосов! Скипаем!')
            self.stats['skips_total'] += 1
            
            next_track = self.track_queue.get_next()
            if next_track:
                await ctx.send(
                    f'▶️ Следующий: {next_track["data"]["artists"]} - {next_track["data"]["title"]} '
                    f'(от @{next_track["requested_by"]})'
                )
            
            self.skip_votes.clear()
        else:
            await ctx.send(f'⏭️ {len(self.skip_votes)}/{self.skip_threshold} (ещё {votes_needed})')
    
    @commands.command(name='forceskip')
    async def force_skip(self, ctx: commands.Context):
        """Принудительный скип (моды)"""
        if not self.is_mod_or_vip(ctx):
            return
        
        await ctx.send(f'⏭️ @{ctx.author.name} скипнул трек!')
        self.skip_votes.clear()
        
        next_track = self.track_queue.get_next()
        if next_track:
            await ctx.send(
                f'▶️ Следующий: {next_track["data"]["artists"]} - {next_track["data"]["title"]}'
            )
    
    @commands.command(name='queue', aliases=['q'])
    async def show_queue(self, ctx: commands.Context):
        """Показать очередь"""
        queue = self.track_queue.get_queue_list()
        
        if not queue:
            await ctx.send('📋 Очередь пуста')
            return
        
        queue_text = ' | '.join([
            f"{i+1}. {t['data']['artists']} - {t['data']['title']}"
            for i, t in enumerate(queue[:3])
        ])
        
        await ctx.send(f'📋 Очередь ({len(queue)}): {queue_text}')
    
    @commands.command(name='clearqueue')
    async def clear_queue(self, ctx: commands.Context):
        """Очистить очередь (моды)"""
        if not self.is_mod_or_vip(ctx):
            return
        
        self.track_queue.clear()
        await ctx.send(f'🗑️ @{ctx.author.name} очистил очередь!')
    
    @commands.command(name='blacklist')
    async def add_blacklist(self, ctx: commands.Context):
        """Добавить в черный список (моды)"""
        if not self.is_mod_or_vip(ctx):
            return
        
        parts = ctx.message.content.split(' ', 1)
        if len(parts) < 2:
            await ctx.send('❌ Укажи название для черного списка!')
            return
        
        track = parts[1].strip().lower()
        self.blacklist.add(track)
        self.save_data()
        
        await ctx.send(f'⛔ Добавлено в черный список: {track}')
    
    @commands.command(name='stats')
    async def show_stats(self, ctx: commands.Context):
        """Статистика бота"""
        top = sorted(
            self.stats['top_requesters'].items(),
            key=lambda x: x[1],
            reverse=True
        )[:3]
        
        top_text = ', '.join([f'{name} ({count})' for name, count in top]) if top else 'нет данных'
        
        await ctx.send(
            f'📊 Треков сыграно: {self.stats["tracks_played"]} | '
            f'Скипов: {self.stats["skips_total"]} | '
            f'Топ: {top_text}'
        )
    
    @commands.command(name='musichelp', aliases=['mhelp'])
    async def music_help(self, ctx: commands.Context):
        """Справка"""
        help_text = (
            '🎵 Команды: '
            '!track [название] (мод/VIP) | '
            '!yes/!no - голосовать | '
            '!voteskip - скип | '
            '!queue - очередь | '
            '!stats - статистика'
        )
        await ctx.send(help_text)


if __name__ == '__main__':
    # Загрузка из .env
    load_dotenv()
    
    TWITCH_TOKEN = os.getenv('TWITCH_TOKEN', 'your_twitch_oauth_token')
    CHANNEL_NAME = os.getenv('CHANNEL_NAME', 'your_channel_name')
    YANDEX_TOKEN = os.getenv('YANDEX_TOKEN', 'your_yandex_token')
    
    if TWITCH_TOKEN == 'your_twitch_oauth_token':
        print('⚠️  Укажи TWITCH_TOKEN!')
        print('Получить: https://twitchtokengenerator.com/')
        exit(1)
    
    if YANDEX_TOKEN == 'your_yandex_token':
        print('⚠️  Укажи YANDEX_TOKEN!')
        print('Запусти: python get_yandex_token.py')
        exit(1)
    
    # ИСПРАВЛЕНИЕ для Python 3.14+
    # Создаем event loop явно
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    
    bot = TwitchMusicBotAdvanced(
        token=TWITCH_TOKEN,
        channel=CHANNEL_NAME,
        yandex_token=YANDEX_TOKEN
    )
    
    print("🚀 Запуск бота...")
    bot.run()