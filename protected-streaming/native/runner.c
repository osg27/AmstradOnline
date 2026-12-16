/* Minimal native, software-rendering libretro frontend. No menu/export/network. */
#define _POSIX_C_SOURCE 200809L
#include "libretro.h"
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <signal.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#define VIDEO_BYTES (1024*1024*4)
#define AUDIO_SAMPLES 262144
#define MAP_SIZE (64+VIDEO_BYTES+AUDIO_SAMPLES*2)
/* ABI: 16 uint32 words then BGRx video and an interleaved S16 stereo ring.
 * [magic,version,video_seq,width,height,fps_milli,rate,audio_write,frame_no,
 *  ready,rotation,reserved...]. Seqlock protects the video copy. */
static uint32_t *header, *video_out;
static int16_t *audio_out;
static unsigned pixel_format=RETRO_PIXEL_FORMAT_0RGB1555, rotation;
static uint16_t pads[2];
static int16_t axes[2][4];
static uint8_t keys[324], mouse_buttons;
static int mouse_x, mouse_y;
static unsigned latest_width, latest_height;
static volatile sig_atomic_t stopping;
static struct retro_keyboard_callback keyboard;
static struct retro_disk_control_callback disks;
static unsigned controller_devices[2]={RETRO_DEVICE_JOYPAD,RETRO_DEVICE_JOYPAD};
static struct { char key[128], value[256]; } options[256];
static unsigned option_count;
static const char *system_dir="/bios", *save_dir="/scratch", *content_dir="/content";

static uint32_t load_word(unsigned i) { return atomic_load_explicit((_Atomic uint32_t*)&header[i], memory_order_acquire); }
static void store_word(unsigned i,uint32_t x) { atomic_store_explicit((_Atomic uint32_t*)&header[i],x,memory_order_release); }
/* Diagnostics words: [11]=stage reached, [12]=error code, [13]=disk image count.
 * Stages: 1 mapped, 2 core opened, 3 core initialised, 4 loading content,
 * 5 content loaded, 6 running (first frame produced). */
static void stage(uint32_t n) { if (header) store_word(11,n); }
static void stop_signal(int sig) { (void)sig; stopping=1; }
static double now_seconds(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC,&t); return t.tv_sec+t.tv_nsec/1e9; }

static bool environment(unsigned command,void *data) {
    switch(command) {
    case RETRO_ENVIRONMENT_GET_SYSTEM_DIRECTORY: *(const char**)data=system_dir; return true;
    case RETRO_ENVIRONMENT_GET_CONTENT_DIRECTORY: *(const char**)data=content_dir; return true;
    case RETRO_ENVIRONMENT_GET_SAVE_DIRECTORY: *(const char**)data=save_dir; return true;
    case RETRO_ENVIRONMENT_SET_PIXEL_FORMAT:
        if (*(unsigned*)data>RETRO_PIXEL_FORMAT_RGB565) return false;
        pixel_format=*(unsigned*)data; return true;
    case RETRO_ENVIRONMENT_SET_ROTATION: rotation=*(unsigned*)data&3; return true;
    case RETRO_ENVIRONMENT_GET_CAN_DUPE: *(bool*)data=true; return true;
    case RETRO_ENVIRONMENT_GET_INPUT_BITMASKS: return true;
    case RETRO_ENVIRONMENT_GET_CORE_OPTIONS_VERSION: *(unsigned*)data=0; return true;
    case RETRO_ENVIRONMENT_GET_VARIABLE_UPDATE: *(bool*)data=false; return true;
    case RETRO_ENVIRONMENT_GET_VARIABLE: {
        struct retro_variable *v=data;
        for(unsigned i=0;i<option_count;i++) if(!strcmp(v->key,options[i].key)) {v->value=options[i].value;return true;}
        v->value=NULL; return false;
    }
    case RETRO_ENVIRONMENT_SET_VARIABLES: {
        for(struct retro_variable *v=data;v&&v->key;v++) {
            bool found=false;
            for(unsigned i=0;i<option_count;i++) if(!strcmp(v->key,options[i].key)) found=true;
            const char *start=v->value?strchr(v->value,';'):NULL;
            if(found||!start||option_count>=256||strlen(v->key)>127) continue;
            while(*++start==' ') {}
            size_t len=strcspn(start,"|"); if(len>255) continue;
            strcpy(options[option_count].key,v->key);
            memcpy(options[option_count].value,start,len);
            options[option_count++].value[len]=0;
        } return true;
    }
    case RETRO_ENVIRONMENT_SET_KEYBOARD_CALLBACK: keyboard=*(struct retro_keyboard_callback*)data;return true;
    case RETRO_ENVIRONMENT_SET_DISK_CONTROL_INTERFACE: disks=*(struct retro_disk_control_callback*)data;return true;
    case RETRO_ENVIRONMENT_GET_INPUT_MAX_USERS: *(unsigned*)data=2;return true;
    case RETRO_ENVIRONMENT_GET_INPUT_DEVICE_CAPABILITIES:
        *(uint64_t*)data=(1ull<<RETRO_DEVICE_JOYPAD)|(1ull<<RETRO_DEVICE_MOUSE)|(1ull<<RETRO_DEVICE_KEYBOARD)|(1ull<<RETRO_DEVICE_ANALOG);return true;
    case RETRO_ENVIRONMENT_SET_CONTROLLER_INFO: {
        const struct retro_controller_info *ports=data;
        for(unsigned port=0;port<2&&ports&&ports[port].types;port++) {
            if(ports[port].num_types>32)return false;
            for(unsigned n=0;n<ports[port].num_types;n++) {
                unsigned id=ports[port].types[n].id;
                if((id&RETRO_DEVICE_MASK)==RETRO_DEVICE_JOYPAD) {controller_devices[port]=id;break;}
            }
        }return true;
    }
    case RETRO_ENVIRONMENT_SET_INPUT_DESCRIPTORS:
    case RETRO_ENVIRONMENT_SET_SUPPORT_NO_GAME: return true;
    case RETRO_ENVIRONMENT_SET_GEOMETRY: return true;
    case RETRO_ENVIRONMENT_SHUTDOWN: stopping=1;return true;
    /* No hardware contexts, VFS, logging, netpacket, filesystem, state or
     * disk-control APIs are exposed over the player protocol. Unsupported
     * core interfaces fail closed and need qualification before approval. */
    default:return false;
    }
}

static void video(const void *data,unsigned width,unsigned height,size_t pitch) {
    if(!data) return;
    if(data==RETRO_HW_FRAME_BUFFER_VALID||!width||!height||width>1024||height>1024) {store_word(12,20);stopping=1;return;}
    unsigned bpp=pixel_format==RETRO_PIXEL_FORMAT_XRGB8888?4:2;
    if(pitch<width*bpp||pitch>65536) {store_word(12,21);stopping=1;return;}
    unsigned output_width=(rotation&1)?height:width, output_height=(rotation&1)?width:height;
    store_word(2,load_word(2)+1);
    for(unsigned y=0;y<height;y++) for(unsigned x=0;x<width;x++) {
        uint32_t color;
        if(bpp==4) memcpy(&color,(const uint8_t*)data+y*pitch+x*4,4);
        else {
            uint16_t p;memcpy(&p,(const uint8_t*)data+y*pitch+x*2,2);
            unsigned r,g,b;
            if(pixel_format==RETRO_PIXEL_FORMAT_RGB565) {r=(p>>11)&31;g=(p>>5)&63;b=p&31;g=(g<<2)|(g>>4);}
            else {r=(p>>10)&31;g=(p>>5)&31;b=p&31;g=(g<<3)|(g>>2);}
            r=(r<<3)|(r>>2);b=(b<<3)|(b>>2);color=(r<<16)|(g<<8)|b;
        }
        unsigned dx=x,dy=y;
        if(rotation==1){dx=y;dy=width-1-x;}
        if(rotation==2){dx=width-1-x;dy=height-1-y;}
        if(rotation==3){dx=height-1-y;dy=x;}
        video_out[dy*output_width+dx]=color&0xffffff;
    }
    header[3]=output_width; header[4]=output_height; header[8]++;
    latest_width=output_width;latest_height=output_height;
    store_word(2,load_word(2)+1);
}
static size_t audio_batch(const int16_t *samples,size_t frames) {
    if(frames>32768) {stopping=1;return frames;}
    uint32_t write=load_word(7);
    for(size_t i=0;i<frames*2;i++) audio_out[(write+i)%AUDIO_SAMPLES]=samples[i];
    store_word(7,write+(uint32_t)(frames*2));return frames;
}
static void audio_sample(int16_t left,int16_t right) {int16_t pair[]={left,right};audio_batch(pair,1);}
static void input_poll(void) {}
static int16_t input_state(unsigned port,unsigned device,unsigned index,unsigned id) {
    if(port>1)return 0;
    device&=RETRO_DEVICE_MASK;
    if(device==RETRO_DEVICE_JOYPAD) return id==RETRO_DEVICE_ID_JOYPAD_MASK?(int16_t)pads[port]:(id<16?!!(pads[port]&(1u<<id)):0);
    if(device==RETRO_DEVICE_KEYBOARD) return id<324?keys[id]:0;
    if(device==RETRO_DEVICE_ANALOG) return index<2&&id<2?axes[port][index*2+id]:0;
    if(device==RETRO_DEVICE_MOUSE) {
        if(id==RETRO_DEVICE_ID_MOUSE_X)return mouse_x;
        if(id==RETRO_DEVICE_ID_MOUSE_Y)return mouse_y;
        if(id==RETRO_DEVICE_ID_MOUSE_LEFT)return !!(mouse_buttons&1);
        if(id==RETRO_DEVICE_ID_MOUSE_RIGHT)return !!(mouse_buttons&2);
        if(id==RETRO_DEVICE_ID_MOUSE_MIDDLE)return !!(mouse_buttons&4);
    }return 0;
}
static void release_input(void) {
    if(keyboard.callback)for(unsigned i=1;i<324;i++)if(keys[i])keyboard.callback(false,i,0,0);
    memset(pads,0,sizeof(pads));memset(axes,0,sizeof(axes));memset(keys,0,sizeof(keys));mouse_x=mouse_y=mouse_buttons=0;
}
static void read_input(int fd) {
    uint32_t event[4];static double last_input;
    for(unsigned n=0;n<512&&read(fd,event,sizeof(event))==sizeof(event);n++) {
        last_input=now_seconds();unsigned kind=event[0],a=event[1],b=event[2],c=event[3];
        if(kind==0)release_input();
        else if(kind==1&&a<2&&b<=65535)pads[a]=b;
        else if(kind==2&&a>0&&a<324&&b<2){keys[a]=b;if(keyboard.callback){
            unsigned mods=(keys[303]||keys[304]?RETROKMOD_SHIFT:0)|(keys[305]||keys[306]?RETROKMOD_CTRL:0)|(keys[307]||keys[308]?RETROKMOD_ALT:0);
            unsigned character=(a>=32&&a<=126)?a:0;
            if((mods&RETROKMOD_SHIFT)&&character>='a'&&character<='z')character-=32;
            keyboard.callback(b,a,b?character:0,(uint16_t)mods);}}
        else if(kind==3){mouse_x=(int32_t)a;mouse_y=(int32_t)b;mouse_buttons=c&7;}
        else if(kind==4&&a<2&&b<4)axes[a][b]=(int16_t)c;
        else if(kind==5&&a<16&&disks.get_num_images&&disks.set_eject_state&&disks.set_image_index&&a<disks.get_num_images()) {
            // Index only: never permit paths or replacement content from input.
            if(disks.set_eject_state(true)){disks.set_image_index(a);disks.set_eject_state(false);}
        }
    }
    if(now_seconds()-last_input>1)release_input();
}

static bool lease_valid(void) {
    FILE *f=fopen("/runtime/lease","r");double deadline=0;
    if(!f)return false;int count=fscanf(f,"%lf",&deadline);fclose(f);
    return count==1&&isfinite(deadline)&&now_seconds()<deadline;
}
static void *watchdog(void *unused) {
    (void)unused;
    for(;;){struct timespec delay={0,200000000};nanosleep(&delay,NULL);
        // Kill even if a core is stuck inside init/load/run/deinit.
        if(!lease_valid())_exit(0);}
    return NULL;
}

#define CORE_FN(ret,name,args) ret (*name) args; *(void**)(&name)=dlsym(core,#name); if(!name)return 3
static int run_game(int argc,char **argv) {
    if(argc!=5)return 2;
    struct rlimit no_dump={0,0};setrlimit(RLIMIT_CORE,&no_dump);
    signal(SIGTERM,stop_signal);signal(SIGINT,stop_signal);
    if(!lease_valid())return 3;
    pthread_t guard;if(pthread_create(&guard,NULL,watchdog,NULL))return 3;
    pthread_detach(guard);
    FILE *opts=fopen("/runtime/options","r");
    if(opts){char line[400];while(fgets(line,sizeof(line),opts)&&option_count<256){
        char *sep=strchr(line,'=');if(!sep)continue;*sep++=0;sep[strcspn(sep,"\r\n")]=0;
        if(strlen(line)<128&&strlen(sep)<256){strcpy(options[option_count].key,line);strcpy(options[option_count++].value,sep);}}
        fclose(opts);}
    int fd=open(argv[3],O_RDWR|O_NOFOLLOW);if(fd<0)return 3;
    struct stat st;if(fstat(fd,&st)||st.st_size!=MAP_SIZE)return 3;
    header=mmap(NULL,MAP_SIZE,PROT_READ|PROT_WRITE,MAP_SHARED,fd,0);if(header==MAP_FAILED)return 3;close(fd);
    video_out=(uint32_t*)((uint8_t*)header+64);audio_out=(int16_t*)((uint8_t*)video_out+VIDEO_BYTES);
    header[0]=0x4f534731;header[1]=1;stage(1);
    int inputs=open(argv[4],O_RDONLY|O_NONBLOCK|O_NOFOLLOW);if(inputs<0)return 3;
    void *core=dlopen(argv[1],RTLD_NOW|RTLD_LOCAL);if(!core)return 5;stage(2);
    CORE_FN(void,retro_set_environment,(retro_environment_t));CORE_FN(void,retro_init,(void));
    CORE_FN(void,retro_deinit,(void));CORE_FN(void,retro_run,(void));CORE_FN(void,retro_unload_game,(void));
    CORE_FN(unsigned,retro_api_version,(void));CORE_FN(void,retro_get_system_info,(struct retro_system_info*));
    CORE_FN(void,retro_get_system_av_info,(struct retro_system_av_info*));CORE_FN(bool,retro_load_game,(const struct retro_game_info*));
    CORE_FN(void,retro_set_video_refresh,(retro_video_refresh_t));CORE_FN(void,retro_set_audio_sample,(retro_audio_sample_t));
    CORE_FN(void,retro_set_audio_sample_batch,(retro_audio_sample_batch_t));CORE_FN(void,retro_set_input_poll,(retro_input_poll_t));
    CORE_FN(void,retro_set_input_state,(retro_input_state_t));
    if(retro_api_version()!=RETRO_API_VERSION)return 3;
    retro_set_environment(environment);retro_set_video_refresh(video);retro_set_audio_sample(audio_sample);
    retro_set_audio_sample_batch(audio_batch);retro_set_input_poll(input_poll);retro_set_input_state(input_state);retro_init();stage(3);
    struct retro_system_info info={0};retro_get_system_info(&info);
    stage(4);struct retro_game_info game={.path=argv[2]};void *content=NULL;
    if(!info.need_fullpath){FILE *f=fopen(argv[2],"rb");if(!f)return 4;
        if(fseek(f,0,SEEK_END))return 4;long length=ftell(f);if(length<=0||length>128*1024*1024)return 4;
        rewind(f);content=malloc(length);if(!content)return 4;
        if(fread(content,1,length,f)!=(size_t)length)return 4;fclose(f);game.data=content;game.size=length;}
    if(!retro_load_game(&game))return 6;stage(5);
    void (*set_controller)(unsigned,unsigned)=NULL;
    *(void**)(&set_controller)=dlsym(core,"retro_set_controller_port_device");
    if(set_controller)for(unsigned port=0;port<2;port++)set_controller(port,controller_devices[port]);
    struct retro_system_av_info av={0};retro_get_system_av_info(&av);
    if(!isfinite(av.timing.fps)||av.timing.fps<45||av.timing.fps>65||!isfinite(av.timing.sample_rate)||av.timing.sample_rate<8000||av.timing.sample_rate>192000)return 7;
    if(disks.get_num_images)store_word(13,disks.get_num_images());
    header[5]=(uint32_t)llround(av.timing.fps*1000);header[6]=(uint32_t)av.timing.sample_rate;
    double next=now_seconds(),step=1/av.timing.fps;
    while(!stopping&&lease_valid()){read_input(inputs);retro_run();mouse_x=mouse_y=0;
        if(latest_width&&latest_height){store_word(9,1);stage(6);}
        next+=step;double current=now_seconds();
        if(next<current-step*2)next=current; // Never accumulate latency indefinitely.
        if(next>current){struct timespec t={(time_t)next,(long)((next-floor(next))*1e9)};clock_nanosleep(CLOCK_MONOTONIC,TIMER_ABSTIME,&t,NULL);}}
    release_input();store_word(9,0);retro_unload_game();retro_deinit();free(content);munmap(header,MAP_SIZE);close(inputs);dlclose(core);return 0;
}

/* Exit codes: 2 usage, 3 setup, 4 content unreadable, 5 core library failed to
 * load, 6 core rejected the content, 7 core reported unusable timing. */
int main(int argc,char **argv) {
    int result=run_game(argc,argv);
    if(header&&result) store_word(12,(uint32_t)result);
    return result;
}
