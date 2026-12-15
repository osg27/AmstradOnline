/* Synthetic integration fixture. No ROM or firmware is embedded. */
#include "libretro.h"
#include <stdint.h>
#include <string.h>
static retro_video_refresh_t video;static retro_audio_sample_batch_t audio;
static retro_input_poll_t poll;static retro_input_state_t input;static retro_environment_t env;
static uint32_t pixels[320*240],frame;
static bool pal;
static bool hang;
void retro_set_environment(retro_environment_t f){env=f;}
void retro_set_video_refresh(retro_video_refresh_t f){video=f;}
void retro_set_audio_sample(retro_audio_sample_t f){(void)f;}
void retro_set_audio_sample_batch(retro_audio_sample_batch_t f){audio=f;}
void retro_set_input_poll(retro_input_poll_t f){poll=f;}
void retro_set_input_state(retro_input_state_t f){input=f;}
void retro_init(void){unsigned format=RETRO_PIXEL_FORMAT_XRGB8888;env(RETRO_ENVIRONMENT_SET_PIXEL_FORMAT,&format);}
void retro_deinit(void){}
unsigned retro_api_version(void){return RETRO_API_VERSION;}
void retro_get_system_info(struct retro_system_info *i){*i=(struct retro_system_info){"OSG Synthetic","1","test",false,false};}
void retro_get_system_av_info(struct retro_system_av_info *i){*i=(struct retro_system_av_info){{320,240,320,240,4.0f/3},{pal?50:60,48000}};}
bool retro_load_game(const struct retro_game_info *i){pal=i&&i->size==4&&!memcmp(i->data,"PAL!",4);hang=i&&i->size==4&&!memcmp(i->data,"HANG",4);return pal||hang||(i&&i->size==4&&!memcmp(i->data,"TEST",4));}
void retro_unload_game(void){}
void retro_run(void){if(hang)for(;;){} poll();uint32_t color=input(0,RETRO_DEVICE_JOYPAD,0,RETRO_DEVICE_ID_JOYPAD_A)?0x00ff00:0xff0000;
 for(unsigned i=0;i<320*240;i++)pixels[i]=color;
 pixels[frame++%(320*240)]=0xffffff;video(pixels,320,240,320*4);
 unsigned count=pal?960:800;int16_t pcm[1920];for(unsigned i=0;i<count;i++)pcm[i*2]=pcm[i*2+1]=((i+frame*count)%96<48?2000:-2000);audio(pcm,count);}
